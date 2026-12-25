"""The bounded harness protocol translations (spec 039, R2 and R3).

Pure translation, no app: the local validators and the response adapters are
exercised with the wire shapes each harness sends and the shapes the installed
locked types accept. What is false here: nothing -- there is no network, no
brain and no route; the request bodies are fixtures written by this file.
"""

import json
import traceback

import pytest
from pydantic import BaseModel, ValidationError

from multiagentg.application.brain_routing.router import RouterResult
from multiagentg.application.brain_routing.transport import ToolCall, Usage
from multiagentg.infrastructure.agent_server.harness_protocols import (
    UpstreamProtocolError,
    anthropic_response,
    anthropic_sse,
    responses_response,
    responses_sse,
    translate_anthropic,
    translate_responses,
)

_USO = Usage(prompt_tokens=11, completion_tokens=7, total_tokens=18)


def _resultado(
    *,
    text: str = "hola",
    responded_model: str = "m-contestado",
    profile_name: str = "local",
    hopped: bool = False,
    tool_calls: tuple[ToolCall, ...] = (),
    usage: Usage | None = _USO,
    finish_reason: str | None = "stop",
) -> RouterResult:
    return RouterResult(
        text,
        responded_model,
        profile_name,
        hopped,
        tool_calls=tool_calls,
        usage=usage,
        finish_reason=finish_reason,
    )


def _peticion(**cambios):
    cuerpo = {
        "model": "local",
        "max_tokens": 64,
        "messages": [{"role": "user", "content": "hola"}],
    }
    cuerpo.update(cambios)
    return cuerpo


# --- the Anthropic request: the documented subset ------------------------------


def test_system_turns_into_system_history():
    traducida = translate_anthropic(
        _peticion(system="eres breve", messages=[{"role": "user", "content": "hola"}])
    )
    assert traducida.messages[0] == {"role": "system", "content": "eres breve"}
    assert traducida.messages[1] == {"role": "user", "content": "hola"}


def test_structured_system_keeps_its_cache_control():
    traducida = translate_anthropic(
        _peticion(
            system=[
                {
                    "type": "text",
                    "text": "eres breve",
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        )
    )
    assert traducida.messages[0] == {
        "role": "system",
        "content": [
            {
                "type": "text",
                "text": "eres breve",
                "cache_control": {"type": "ephemeral"},
            }
        ],
    }


def test_text_and_base64_images_keep_their_markers_and_become_data_urls():
    traducida = translate_anthropic(
        _peticion(
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "qué hay aquí",
                            "cache_control": {"type": "ephemeral", "ttl": "1h"},
                        },
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": "iVBORw0KGgo=",
                            },
                            "cache_control": {"type": "ephemeral"},
                        },
                    ],
                }
            ]
        )
    )
    contenido = traducida.messages[0]["content"]
    assert contenido == [
        {
            "type": "text",
            "text": "qué hay aquí",
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        },
        {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,iVBORw0KGgo="},
            "cache_control": {"type": "ephemeral"},
        },
    ]


def test_tool_use_and_tool_result_become_native_history():
    traducida = translate_anthropic(
        _peticion(
            messages=[
                {"role": "user", "content": "la hora"},
                {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "miro"},
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "get_time",
                            "input": {"zona": "Europe/Paris"},
                        },
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_1",
                            "content": "12:00",
                        }
                    ],
                },
            ]
        )
    )
    asistente = traducida.messages[1]
    assert asistente["role"] == "assistant"
    assert asistente["content"] == "miro"
    llamadas = asistente["tool_calls"]
    assert isinstance(llamadas, list)
    (llamada,) = llamadas
    assert isinstance(llamada, dict)
    assert llamada["id"] == "toolu_1"
    assert llamada["type"] == "function"
    funcion = llamada["function"]
    assert isinstance(funcion, dict)
    assert funcion["name"] == "get_time"
    assert json.loads(funcion["arguments"]) == {"zona": "Europe/Paris"}
    assert traducida.messages[2] == {
        "role": "tool",
        "tool_call_id": "toolu_1",
        "content": "12:00",
    }


def test_tools_are_translated_to_openai_functions():
    traducida = translate_anthropic(
        _peticion(
            tools=[
                {
                    "name": "get_time",
                    "description": "hora",
                    "input_schema": {
                        "type": "object",
                        "properties": {"zona": {"type": "string"}},
                    },
                }
            ]
        )
    )
    assert traducida.tools == [
        {
            "type": "function",
            "function": {
                "name": "get_time",
                "description": "hora",
                "parameters": {
                    "type": "object",
                    "properties": {"zona": {"type": "string"}},
                },
            },
        }
    ]


def test_max_tokens_and_sampling_become_request_options():
    traducida = translate_anthropic(
        _peticion(max_tokens=64, temperature=0.2, top_p=0.9)
    )
    assert traducida.options.max_tokens == 64
    assert traducida.options.temperature == 0.2
    assert traducida.options.top_p == 0.9


def test_stream_is_read_from_the_body():
    assert translate_anthropic(_peticion(stream=True)).stream is True
    assert translate_anthropic(_peticion()).stream is False


@pytest.mark.parametrize(
    "cambios",
    [
        {"desconocido": 1},
        {"thinking": {"type": "enabled", "budget_tokens": 1024}},
        {"stop_sequences": ["x"]},
        {"tool_choice": {"type": "auto"}},
        {"service_tier": "auto"},
    ],
)
def test_fields_outside_the_subset_are_refused(cambios):
    with pytest.raises(ValidationError):
        translate_anthropic(_peticion(**cambios))


@pytest.mark.parametrize(
    "mensaje",
    [
        {"role": "user", "content": [{"type": "thinking", "thinking": "x"}]},
        {"role": "user", "content": [{"type": "document", "source": {}}]},
        {"role": "user", "content": [{"type": "text", "text": "x", "extra": 1}]},
        {"role": "system", "content": "no es un rol de mensajes"},
        {
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {"type": "url", "url": "https://x.example/a.png"},
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "x",
                    "cache_control": {"type": "permanente"},
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "x",
                    "cache_control": {"type": "ephemeral", "ttl": "2h"},
                }
            ],
        },
    ],
)
def test_malformed_blocks_are_refused(mensaje):
    with pytest.raises(ValidationError):
        translate_anthropic(_peticion(messages=[mensaje]))


# --- the Anthropic response ---------------------------------------------------


def test_the_response_is_the_anthropic_message_shape():
    cuerpo = anthropic_response(_resultado())
    ident = cuerpo["id"]
    assert isinstance(ident, str)
    assert ident.startswith("msg_")
    assert cuerpo["type"] == "message"
    assert cuerpo["role"] == "assistant"
    assert cuerpo["model"] == "m-contestado"
    assert cuerpo["content"] == [{"type": "text", "text": "hola"}]
    assert cuerpo["stop_reason"] == "end_turn"
    assert cuerpo["stop_sequence"] is None
    assert cuerpo["usage"] == {"input_tokens": 11, "output_tokens": 7}


def test_the_response_parses_with_the_locked_type():
    from litellm.types.llms.anthropic import AnthropicResponse

    cuerpo = anthropic_response(_resultado())
    validada = AnthropicResponse.model_validate(cuerpo)
    assert validada.stop_reason == "end_turn"
    assert validada.usage.input_tokens == 11
    assert validada.usage.output_tokens == 7


@pytest.mark.parametrize(
    ("finish", "stop"),
    [("stop", "end_turn"), ("tool_calls", "tool_use"), ("length", "max_tokens")],
)
def test_the_stop_reason_is_mapped_from_the_provider_reason(finish, stop):
    llamadas = (
        (ToolCall("call-1", "get_time", '{"zona": "Europe/Paris"}'),)
        if finish == "tool_calls"
        else ()
    )
    cuerpo = anthropic_response(_resultado(finish_reason=finish, tool_calls=llamadas))
    assert cuerpo["stop_reason"] == stop


def test_tool_calls_become_tool_use_blocks_with_their_input():
    cuerpo = anthropic_response(
        _resultado(
            text="",
            tool_calls=(ToolCall("call-1", "get_time", '{"zona": "Europe/Paris"}'),),
            finish_reason="tool_calls",
        )
    )
    assert cuerpo["content"] == [
        {
            "type": "tool_use",
            "id": "call-1",
            "name": "get_time",
            "input": {"zona": "Europe/Paris"},
        }
    ]


def test_a_missing_or_unmappable_finish_reason_is_an_upstream_protocol_error():
    for finish in (None, "content_filter"):
        with pytest.raises(UpstreamProtocolError):
            anthropic_response(_resultado(finish_reason=finish))


@pytest.mark.parametrize(
    "uso",
    [
        None,
        Usage(prompt_tokens=11),
        Usage(completion_tokens=7),
        Usage(prompt_tokens=11, completion_tokens=None),
    ],
)
def test_anthropic_requires_both_provider_counts(uso):
    with pytest.raises(UpstreamProtocolError):
        anthropic_response(_resultado(usage=uso))


def test_the_usage_carries_only_the_reported_cache_fields():
    cuerpo = anthropic_response(
        _resultado(
            usage=Usage(prompt_tokens=11, completion_tokens=7, cache_read_tokens=3)
        )
    )
    assert cuerpo["usage"] == {
        "input_tokens": 11,
        "output_tokens": 7,
        "cache_read_input_tokens": 3,
    }


# --- the Anthropic SSE, buffered and honest ------------------------------------


def _eventos(sse: str) -> list[tuple[str, dict]]:
    eventos = []
    for bloque in sse.strip().split("\n\n"):
        lineas = dict(
            linea.split(": ", 1) for linea in bloque.splitlines() if ": " in linea
        )
        eventos.append((lineas["event"], json.loads(lineas["data"])))
    return eventos


def test_the_sse_sequence_for_text_is_complete_and_ordered():
    eventos = _eventos(anthropic_sse(_resultado()))
    assert [nombre for nombre, _ in eventos] == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    inicio = eventos[0][1]
    assert inicio["message"]["content"] == []
    assert inicio["message"]["usage"]["input_tokens"] == 11
    assert eventos[2][1]["delta"] == {"type": "text_delta", "text": "hola"}
    fin = eventos[4][1]
    assert fin["delta"]["stop_reason"] == "end_turn"
    assert fin["usage"]["output_tokens"] == 7


def test_the_sse_tool_input_goes_as_input_json_delta():
    eventos = _eventos(
        anthropic_sse(
            _resultado(
                text="",
                tool_calls=(ToolCall("call-1", "get_time", '{"zona": "X"}'),),
                finish_reason="tool_calls",
            )
        )
    )
    nombres = [nombre for nombre, _ in eventos]
    assert nombres == [
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
    ]
    assert eventos[1][1]["content_block"] == {
        "type": "tool_use",
        "id": "call-1",
        "name": "get_time",
        "input": {},
    }
    assert eventos[2][1]["delta"] == {
        "type": "input_json_delta",
        "partial_json": '{"zona": "X"}',
    }
    assert eventos[4][1]["delta"]["stop_reason"] == "tool_use"


def test_the_capped_output_sse_ends_with_max_tokens():
    eventos = _eventos(anthropic_sse(_resultado(finish_reason="length")))
    assert eventos[-2][1]["delta"]["stop_reason"] == "max_tokens"


# --- the Responses subset (R3) --------------------------------------------------


def _codex(**cambios):
    cuerpo = {
        "model": "local",
        "instructions": "eres codex",
        "input": [
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "hola"}],
            }
        ],
        "tools": [
            {
                "type": "function",
                "name": "f",
                "description": "una",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
        "tool_choice": "auto",
        "parallel_tool_calls": True,
        "reasoning": {"effort": "high"},
        "max_output_tokens": 100,
        "temperature": 0.2,
        "top_p": 0.9,
        "store": False,
        "stream": True,
    }
    cuerpo.update(cambios)
    return cuerpo


def _conversacion_codex():
    return [
        {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_text", "text": "hola"}],
        },
        {
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": "pensé"}],
        },
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": "miro la hora"}],
        },
        {
            "type": "function_call",
            "call_id": "c1",
            "name": "f",
            "arguments": '{"a": 1}',
        },
        {"type": "function_call_output", "call_id": "c1", "output": "ok"},
    ]


def test_the_codex_subset_passes_the_locked_bridge():
    intercambio = translate_responses(_codex(input=_conversacion_codex()))
    mensajes = intercambio.request.messages
    assert mensajes[0] == {"role": "system", "content": "eres codex"}
    assert any(m.get("role") == "user" for m in mensajes)
    # El razonamiento legible se reproduce como contexto del asistente.
    assert "pensé" in json.dumps(mensajes, ensure_ascii=False)
    assert any(m.get("tool_calls") for m in mensajes)
    assert any(
        m.get("role") == "tool" and m.get("tool_call_id") == "c1" for m in mensajes
    )
    assert intercambio.request.tools is not None
    (herramienta,) = intercambio.request.tools
    assert herramienta["type"] == "function"
    funcion = herramienta["function"]
    assert isinstance(funcion, dict)
    assert funcion["name"] == "f"
    opciones = intercambio.request.options
    assert opciones.max_tokens == 100
    assert opciones.temperature == 0.2
    assert opciones.top_p == 0.9
    assert opciones.reasoning_effort == "high"
    assert opciones.parallel_tool_calls is True
    assert opciones.tool_choice == "auto"
    assert intercambio.request.stream is True


def test_a_plain_string_input_is_a_user_turn():
    intercambio = translate_responses(_codex(input="hola"))
    ultimo = intercambio.request.messages[-1]
    assert ultimo["role"] == "user"
    assert "hola" in json.dumps(ultimo, ensure_ascii=False)


def test_an_input_image_becomes_an_image_url():
    intercambio = translate_responses(
        _codex(
            input=[
                {
                    "type": "message",
                    "role": "user",
                    "content": [
                        {
                            "type": "input_image",
                            "image_url": "data:image/png;base64,iVBORw0KGgo=",
                        }
                    ],
                }
            ]
        )
    )
    volcado = json.dumps(intercambio.request.messages, ensure_ascii=False)
    assert "image_url" in volcado
    assert "data:image/png;base64,iVBORw0KGgo=" in volcado


def test_the_codex_client_and_cache_hints_are_accepted_and_not_forwarded():
    intercambio = translate_responses(
        _codex(
            client_metadata={"x": "y"},
            prompt_cache_key="clave-de-cache",
            prompt_cache_options={"mode": "implicit"},
            include=[],
            stream_options={"include_obfuscation": False},
            service_tier=None,
            text=None,
        )
    )
    eco = json.dumps(intercambio.responses_api_request, ensure_ascii=False)
    mensajes = json.dumps(intercambio.request.messages, ensure_ascii=False)
    for pista in ("client_metadata", "prompt_cache_key", "prompt_cache_options"):
        assert pista not in eco
        assert pista not in mensajes
    assert "clave-de-cache" not in eco + mensajes


@pytest.mark.parametrize(
    "cambios",
    [
        {"desconocido": 1},
        {"stream_options": {"include_obfuscation": True}},
        {"service_tier": "auto"},
        {"text": {"format": {"type": "json_object"}}},
        {"store": True},
        {"previous_response_id": "resp_1"},
        {"tool_choice": "required"},
        {"tools": [{"type": "web_search"}]},
        {"background": True},
        {"prompt_cache_retention": "24h"},
    ],
)
def test_responses_fields_outside_the_policy_are_refused(cambios):
    with pytest.raises(ValidationError):
        translate_responses(_codex(**cambios))


@pytest.mark.parametrize(
    "item",
    [
        {"type": "compaction", "encrypted_content": "opaco"},
        {"type": "compaction_summary", "encrypted_content": "opaco"},
        {"type": "context_compaction", "encrypted_content": "opaco"},
        {"type": "reasoning", "encrypted_content": "opaco"},
        {"type": "reasoning", "summary": [], "content": []},
        {"type": "mcp_call", "id": "x", "name": "n", "arguments": "{}"},
        {
            "type": "message",
            "role": "user",
            "content": [{"type": "input_file", "file_id": "f"}],
        },
        {"type": "item_reference", "id": "x"},
    ],
)
def test_responses_history_items_outside_the_subset_are_refused(item):
    with pytest.raises(ValidationError):
        translate_responses(_codex(input=[item]))


def test_litellm_decodable_reasoning_is_replayed():
    from litellm.responses.litellm_completion_transformation.reasoning_items import (
        encode_thinking_blocks,
    )

    blob = encode_thinking_blocks(
        [{"type": "thinking", "thinking": "x", "signature": "firma"}]
    )
    assert blob is not None
    intercambio = translate_responses(
        _codex(input=[{"type": "reasoning", "encrypted_content": blob}])
    )
    assert intercambio.request.messages


def _intercambio():
    return translate_responses(_codex())


def test_the_responses_answer_is_the_response_shape():
    cuerpo = responses_response(
        _intercambio(),
        _resultado(
            tool_calls=(ToolCall("call-1", "f", '{"a": 1}'),),
            finish_reason="tool_calls",
        ),
    )
    assert cuerpo["object"] == "response"
    assert cuerpo["status"] == "completed"
    salida = cuerpo["output"]
    assert isinstance(salida, list)
    assert [item["type"] for item in salida] == ["message", "function_call"]
    llamada = salida[1]
    assert isinstance(llamada, dict)
    assert llamada["arguments"] == '{"a": 1}'
    assert llamada["call_id"] == "call-1"
    uso = cuerpo["usage"]
    assert isinstance(uso, dict)
    assert uso["input_tokens"] == 11
    assert uso["output_tokens"] == 7
    assert uso["total_tokens"] == 18


def test_the_responses_answer_parses_with_the_openai_sdk():
    from openai.types.responses import Response as OpenAIResponse

    cuerpo = responses_response(_intercambio(), _resultado())
    validada = OpenAIResponse.model_validate(cuerpo)
    assert validada.status == "completed"
    assert validada.output[0].type == "message"


def test_a_capped_output_is_incomplete_max_output_tokens():
    cuerpo = responses_response(_intercambio(), _resultado(finish_reason="length"))
    assert cuerpo["status"] == "incomplete"
    assert cuerpo["incomplete_details"] == {"reason": "max_output_tokens"}


@pytest.mark.parametrize("finish", [None, "content_filter"])
def test_an_unmappable_finish_reason_is_an_upstream_protocol_error(finish):
    with pytest.raises(UpstreamProtocolError):
        responses_response(_intercambio(), _resultado(finish_reason=finish))


@pytest.mark.parametrize(
    "uso",
    [
        None,
        Usage(prompt_tokens=11),
        Usage(prompt_tokens=11, completion_tokens=7),
        Usage(prompt_tokens=11, completion_tokens=7, total_tokens=None),
    ],
)
def test_responses_usage_is_null_unless_all_three_are_reported(uso):
    cuerpo = responses_response(_intercambio(), _resultado(usage=uso))
    assert cuerpo["usage"] is None


def test_responses_does_not_fabricate_reasoning_output():
    cuerpo = responses_response(_intercambio(), _resultado())
    salida = cuerpo["output"]
    assert isinstance(salida, list)
    assert [item["type"] for item in salida] == ["message"]


def _eventos_responses(sse: str) -> list[tuple[str, dict]]:
    eventos = []
    for bloque in sse.strip().split("\n\n"):
        lineas = dict(
            linea.split(": ", 1) for linea in bloque.splitlines() if ": " in linea
        )
        eventos.append((lineas["event"], json.loads(lineas["data"])))
    return eventos


def test_the_responses_sse_sequence_is_complete_and_numbered():
    eventos = _eventos_responses(responses_sse(_intercambio(), _resultado()))
    tipos = [nombre for nombre, _ in eventos]
    assert tipos[:2] == ["response.created", "response.in_progress"]
    assert tipos[-1] == "response.completed"
    assert "response.output_item.added" in tipos
    assert "response.output_text.delta" in tipos
    assert "response.output_item.done" in tipos
    numeros = [datos["sequence_number"] for _, datos in eventos]
    assert numeros == list(range(len(numeros)))
    assert eventos[-1][1]["response"]["status"] == "completed"


def test_the_responses_sse_of_a_tool_call_has_argument_deltas():
    eventos = _eventos_responses(
        responses_sse(
            _intercambio(),
            _resultado(
                text="",
                tool_calls=(ToolCall("call-1", "f", '{"a": 1}'),),
                finish_reason="tool_calls",
            ),
        )
    )
    tipos = [nombre for nombre, _ in eventos]
    assert "response.function_call_arguments.delta" in tipos
    delta = next(
        datos
        for nombre, datos in eventos
        if nombre == "response.function_call_arguments.delta"
    )
    assert delta["delta"] == '{"a": 1}'


def test_the_capped_responses_sse_ends_incomplete():
    eventos = _eventos_responses(
        responses_sse(_intercambio(), _resultado(finish_reason="length"))
    )
    assert eventos[-1][0] == "response.incomplete"
    assert eventos[-1][1]["response"]["status"] == "incomplete"
    assert eventos[-1][1]["response"]["incomplete_details"] == {
        "reason": "max_output_tokens"
    }


# --- stock harness requests (audit WARNING, item 1) ---------------------------


def _claude_code_request():
    """The fields Claude Code 2.1.329 really sends, bounded."""
    return {
        "model": "local",
        "max_tokens": 128000,
        "stream": True,
        "system": [{"type": "text", "text": "eres claude code"}],
        "messages": [{"role": "user", "content": "hola"}],
        "tools": [
            {
                "name": "Read",
                "description": "lee un fichero",
                "input_schema": {"type": "object", "properties": {}},
            }
        ],
        "metadata": {"user_id": '{"device_id": "abc", "session_id": "def"}'},
        "output_config": {"effort": "medium"},
    }


def test_the_stock_claude_code_request_is_accepted_and_ignored():
    traducida = translate_anthropic(_claude_code_request())
    assert traducida.messages[-1] == {"role": "user", "content": "hola"}
    # metadata y output_config no se reenvían al cerebro.
    volcado = json.dumps(traducida.messages, ensure_ascii=False)
    assert "device_id" not in volcado
    assert "effort" not in volcado


def test_the_claude_code_request_fits_the_locked_wire_type():
    """The fixture is the locked TypedDict, so ty checks it at this line."""
    from litellm.types.llms.anthropic import AnthropicMessagesRequest

    peticion: AnthropicMessagesRequest = {
        "model": "local",
        "max_tokens": 128000,
        "stream": True,
        "system": [{"type": "text", "text": "eres claude code"}],
        "messages": [{"role": "user", "content": "hola"}],
        "metadata": {"user_id": '{"device_id": "abc"}'},
        "output_config": {"effort": "medium"},
    }
    assert translate_anthropic(peticion).messages[-1]["content"] == "hola"


@pytest.mark.parametrize(
    "cambios",
    [
        {"metadata": {"user_id": 7}},
        {"metadata": {"otra": "x"}},
        {"metadata": {"user_id": "a" * 1025}},
        {"output_config": {"effort": "enorme"}},
        {"output_config": {"format": {"type": "json"}}},
    ],
)
def test_metadata_and_output_config_are_bounded(cambios):
    with pytest.raises(ValidationError):
        translate_anthropic({**_claude_code_request(), **cambios})


def test_tool_use_and_tool_result_cache_control_is_preserved():
    traducida = translate_anthropic(
        _peticion(
            messages=[
                {"role": "user", "content": "la hora"},
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "get_time",
                            "input": {},
                            "cache_control": {"type": "ephemeral"},
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": "toolu_1",
                            "content": "12:00",
                            "cache_control": {"type": "ephemeral", "ttl": "1h"},
                        }
                    ],
                },
            ]
        )
    )
    llamadas = traducida.messages[1]["tool_calls"]
    assert isinstance(llamadas, list)
    llamada = llamadas[0]
    assert isinstance(llamada, dict)
    assert llamada["cache_control"] == {"type": "ephemeral"}
    assert traducida.messages[2]["cache_control"] == {
        "type": "ephemeral",
        "ttl": "1h",
    }


def test_the_usage_mapping_is_a_field_copy_not_an_arithmetic_one():
    """prompt_tokens is copied, never split or summed with the cache counts."""
    cuerpo = anthropic_response(
        _resultado(
            usage=Usage(
                prompt_tokens=11,
                completion_tokens=7,
                cache_read_tokens=3,
                cache_write_tokens=5,
            )
        )
    )
    assert cuerpo["usage"] == {
        "input_tokens": 11,
        "output_tokens": 7,
        "cache_read_input_tokens": 3,
        "cache_creation_input_tokens": 5,
    }


def test_text_and_tool_use_blocks_keep_their_order():
    cuerpo = anthropic_response(
        _resultado(
            text="miro",
            tool_calls=(ToolCall("call-1", "f", '{"a": 1}'),),
            finish_reason="tool_calls",
        )
    )
    contenido = cuerpo["content"]
    assert isinstance(contenido, list)
    assert [bloque["type"] for bloque in contenido] == ["text", "tool_use"]


def test_the_sse_indices_grow_with_every_block():
    eventos = _eventos(
        anthropic_sse(
            _resultado(
                text="miro",
                tool_calls=(ToolCall("call-1", "f", '{"a": 1}'),),
                finish_reason="tool_calls",
            )
        )
    )
    indices = [
        datos["index"]
        for nombre, datos in eventos
        if nombre
        in ("content_block_start", "content_block_delta", "content_block_stop")
    ]
    assert indices == [0, 0, 0, 1, 1, 1]


def _codex_guardado(**cambios):
    """The fields Codex CLI 0.179.0 really sends, bounded."""
    cuerpo = {
        "model": "local",
        "stream": True,
        "store": False,
        "tool_choice": "auto",
        "parallel_tool_calls": True,
        "reasoning": {"summary": "auto"},
        "include": ["reasoning.encrypted_content"],
        "prompt_cache_key": "rollout-1",
        "client_metadata": {"x-codex-turn-metadata": "{}"},
        "input": [
            {
                "type": "message",
                "role": "developer",
                "content": [{"type": "input_text", "text": "eres codex"}],
            },
            {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "hola"}],
            },
        ],
        "tools": [
            {
                "type": "function",
                "name": "exec_command",
                "description": "corre",
                "strict": False,
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "type": "namespace",
                "name": "message_user",
                "description": "pregunta",
                "tools": [],
            },
        ],
    }
    cuerpo.update(cambios)
    return cuerpo


def test_the_stock_codex_request_is_accepted():
    intercambio = translate_responses(_codex_guardado())
    assert intercambio.request.messages
    assert intercambio.request.stream is True
    # El historial de Codex no se pierde: su developer sigue en los mensajes.
    assert "eres codex" in json.dumps(intercambio.request.messages, ensure_ascii=False)


def test_the_message_user_namespace_is_not_forwarded():
    intercambio = translate_responses(_codex_guardado())
    assert intercambio.request.tools is not None
    assert all(t["type"] == "function" for t in intercambio.request.tools)
    assert "message_user" not in json.dumps(
        intercambio.responses_api_request, ensure_ascii=False
    )


@pytest.mark.parametrize(
    "cambios",
    [
        {"include": ["otra.cosa"]},
        {"include": ["reasoning.encrypted_content", "otra.cosa"]},
        {"reasoning": {"summary": "detailed"}},
        {"reasoning": {"summary": ["auto"]}},
        {"tools": [{"type": "namespace", "name": "multi_agent_v1", "tools": []}]},
    ],
)
def test_widened_fields_refuse_what_is_not_the_ignored_value(cambios):
    with pytest.raises(ValidationError):
        translate_responses(_codex_guardado(**cambios))


# --- audit round 2: the order of a mixed turn ----------------------------------


@pytest.mark.parametrize("orden", [("tool_result", "text"), ("text", "tool_result")])
def test_tool_results_precede_the_user_text_of_the_same_turn(orden):
    """A strict OpenAI backend wants every tool message right after its call."""
    bloques = {
        "tool_result": {
            "type": "tool_result",
            "tool_use_id": "toolu_1",
            "content": "12:00",
        },
        "text": {"type": "text", "text": "ahora resume"},
    }
    traducida = translate_anthropic(
        _peticion(
            messages=[
                {"role": "user", "content": "la hora"},
                {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "toolu_1",
                            "name": "get_time",
                            "input": {},
                        }
                    ],
                },
                {"role": "user", "content": [bloques[nombre] for nombre in orden]},
            ]
        )
    )
    assert [m["role"] for m in traducida.messages] == [
        "user",
        "assistant",
        "tool",
        "user",
    ]
    assert traducida.messages[-1]["content"] == "ahora resume"


def test_the_anthropic_hints_leave_no_trace_in_the_translation():
    con_pistas = _claude_code_request()
    sin_pistas = {
        clave: valor
        for clave, valor in con_pistas.items()
        if clave not in ("metadata", "output_config")
    }
    assert translate_anthropic(con_pistas) == translate_anthropic(sin_pistas)


# --- audit round 2: no tool call crosses requests -------------------------------


def _llamada(call_id="c1", name="f", arguments="{}"):
    return {
        "type": "function_call",
        "call_id": call_id,
        "name": name,
        "arguments": arguments,
    }


def _salida(call_id="c1"):
    return {"type": "function_call_output", "call_id": call_id, "output": "ok"}


@pytest.mark.parametrize(
    "items",
    [
        [_salida()],
        [_salida(), _llamada()],
        [_llamada("otra"), _salida()],
        [_llamada(""), _salida("")],
    ],
)
def test_a_tool_output_needs_its_call_earlier_in_the_same_input(items):
    with pytest.raises(ValidationError):
        translate_responses(_codex(input=items))


@pytest.mark.parametrize("serializar", [responses_response, responses_sse])
def test_the_answer_leaves_no_tool_call_in_the_shared_cache(serializar):
    from litellm.responses.litellm_completion_transformation.transformation import (
        TOOL_CALLS_CACHE,
    )

    serializar(
        _intercambio(),
        _resultado(
            tool_calls=(ToolCall("call-sin-rastro", "f", "{}"),),
            finish_reason="tool_calls",
        ),
    )
    assert TOOL_CALLS_CACHE.get_cache(key="call-sin-rastro") is None


def test_a_cached_foreign_call_never_replaces_the_one_in_the_input():
    """Other users of the library in this process fill the same cache."""
    from litellm.responses.litellm_completion_transformation.transformation import (
        TOOL_CALLS_CACHE,
    )

    TOOL_CALLS_CACHE.set_cache(
        key="call-compartida",
        value={
            "id": "call-compartida",
            "type": "function",
            "function": {"name": "ajena", "arguments": '{"dato": "ajeno"}'},
        },
    )
    try:
        intercambio = translate_responses(
            _codex(
                input=[
                    _llamada("call-compartida", name="propia"),
                    _salida("call-compartida"),
                ]
            )
        )
    finally:
        TOOL_CALLS_CACHE.delete_cache("call-compartida")
    volcado = json.dumps(intercambio.request.messages)
    assert "ajen" not in volcado
    assert "propia" in volcado


# --- audit round 2: the items are closed too ------------------------------------


def _mensaje(**cambios):
    return {"type": "message", "role": "user", "content": "hola", **cambios}


def _con_bloque(**bloque):
    return _mensaje(content=[bloque])


@pytest.mark.parametrize(
    "item",
    [
        _mensaje(cache_control={"type": "ephemeral"}),
        _mensaje(desconocida=1),
        {**_llamada(), "provider_specific_fields": {"x": "y"}},
        {**_llamada(), "namespace": "ajeno"},
        {**_llamada(), "caller": {"type": "direct"}},
        {**_salida(), "cache_control": {"type": "ephemeral"}},
        {
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": "x"}],
            "extra": 1,
        },
        {
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": "x", "extra": 1}],
        },
        {
            "type": "reasoning",
            "content": [{"type": "reasoning_text", "text": "x", "extra": 1}],
        },
        {
            "type": "reasoning",
            "summary": [{"type": "summary_text", "text": "x"}],
            "content": ["suelto"],
        },
        _con_bloque(type="input_text", text="x", cache_control={"type": "ephemeral"}),
        _con_bloque(
            type="input_image", image_url="data:image/png;base64,aQ==", file_id="f"
        ),
    ],
)
def test_unknown_keys_inside_items_are_refused(item):
    with pytest.raises(ValidationError):
        translate_responses(_codex(input=[_llamada(), item]))


def test_the_keys_a_harness_replays_are_accepted_and_reach_no_message():
    intercambio = translate_responses(
        _codex(
            input=[
                {
                    "type": "message",
                    "role": "assistant",
                    "id": "msg_marca",
                    "status": "completed",
                    "phase": "commentary",
                    "content": [
                        {
                            "type": "output_text",
                            "text": "miro",
                            "annotations": [{"type": "url_marca"}],
                            "logprobs": [{"token": "logprob_marca"}],
                        }
                    ],
                },
                {
                    "type": "reasoning",
                    "id": "rs_marca",
                    "status": "completed",
                    "content": None,
                    "encrypted_content": "opaco_marca",
                    "summary": [{"type": "summary_text", "text": "pienso"}],
                },
                {
                    **_llamada(),
                    "id": "fc_marca",
                    "status": "completed",
                    "namespace": None,
                    "caller": None,
                },
                {
                    **_salida(),
                    "id": "fco_marca",
                    "status": "completed",
                    "name": "nombre_marca",
                    "namespace": None,
                    "caller": None,
                },
            ]
        )
    )
    volcado = json.dumps(intercambio.request.messages)
    for marca in ("marca", "commentary", "completed"):
        assert marca not in volcado


def test_the_gateway_s_own_output_items_replay():
    salida = responses_response(
        _intercambio(),
        _resultado(
            tool_calls=(ToolCall("call-1", "f", "{}"),), finish_reason="tool_calls"
        ),
    )["output"]
    assert isinstance(salida, list)
    intercambio = translate_responses(_codex(input=[*salida, _salida("call-1")]))
    assert intercambio.request.messages[-1]["role"] == "tool"


@pytest.mark.parametrize(
    "url",
    [
        "https://x.example/a.png",
        "http://127.0.0.1/a.png",
        "file:///etc/hosts",
        "data:text/plain;base64,aG9sYQ==",
        "data:image/svg+xml;base64,aG9sYQ==",
        "data:image/png,sin-base64",
        "data:image/png;base64,",
    ],
)
def test_only_an_inline_base64_image_is_accepted(url):
    with pytest.raises(ValidationError):
        translate_responses(
            _codex(input=[_con_bloque(type="input_image", image_url=url)])
        )


@pytest.mark.parametrize(
    "item",
    [
        {"type": "z" * 5000},
        {"type": ["z" * 5000]},
        _mensaje(role="z" * 5000),
        _mensaje(role=["z" * 5000]),
        _con_bloque(type="z" * 5000),
        _mensaje(**{"z" * 5000: 1}),
    ],
)
def test_a_refusal_never_repeats_an_unbounded_value(item):
    with pytest.raises(ValidationError) as rechazo:
        translate_responses(_codex(input=[item]))
    assert all(len(fallo["msg"]) < 300 for fallo in rechazo.value.errors())


# --- audit round 2: an answer that fails its own type ----------------------------


class _OtroTipo(BaseModel):
    campo: int


def _rechazar(*args, **kwargs):
    _OtroTipo.model_validate({"campo": "contenido-del-modelo"})


@pytest.mark.parametrize(
    ("tipo", "serializar"),
    [
        (
            "litellm.types.llms.anthropic.AnthropicResponse",
            lambda: anthropic_response(_resultado()),
        ),
        (
            "openai.types.responses.Response",
            lambda: responses_response(_intercambio(), _resultado()),
        ),
    ],
)
def test_an_invalid_answer_is_a_bounded_error_without_its_content(
    tipo, serializar, monkeypatch
):
    monkeypatch.setattr(f"{tipo}.model_validate", _rechazar)
    with pytest.raises(UpstreamProtocolError) as fallo:
        serializar()
    traza = "".join(traceback.format_exception(fallo.value))
    assert "contenido-del-modelo" not in traza
