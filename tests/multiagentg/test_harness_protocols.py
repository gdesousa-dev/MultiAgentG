"""The bounded harness protocol translations (spec 039, R2 and R3).

Pure translation, no app: the local validators and the response adapters are
exercised with the wire shapes each harness sends and the shapes the installed
locked types accept. What is false here: nothing -- there is no network, no
brain and no route; the request bodies are fixtures written by this file.
"""

import json

import pytest
from pydantic import ValidationError

from multiagentg.application.brain_routing.router import RouterResult
from multiagentg.application.brain_routing.transport import ToolCall, Usage
from multiagentg.infrastructure.agent_server.harness_protocols import (
    UpstreamProtocolError,
    anthropic_response,
    anthropic_sse,
    translate_anthropic,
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
        {"metadata": {"user_id": "u"}},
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
