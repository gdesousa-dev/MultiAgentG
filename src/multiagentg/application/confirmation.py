"""La puerta que pregunta antes de tocar.

Escrita por nosotros, no cortada de ningún componente: en AgentServer la pregunta la
pintaba `rich` en la terminal, y el color se quedó fuera cuando C6 subió las
políticas a dominio. Lo que faltaba era el otro lado —el `bool` de
`should_confirm` no se convertía en nada— y aquí está, en su tamaño justo.

El contrato es corto y sin efectos: recibe la política vigente, el riesgo de lo que
se va a despachar y el comando; devuelve el `CodePrompt` del slice 1 con la
pregunta en `pending`, o `None` cuando la política dice que no hace falta
preguntar. No ejecuta, no espera la respuesta ni conoce el transporte: mover el
`status` de `pending` a `resolved` le toca a quien recoja la contestación, y decidir
*qué* se despacha después, al bucle.

Que la política sea un argumento —no un global— es lo que permite que sea la de la
sesión o la del servidor según dónde se monte; y que la función sea pura, que se
pueda consultar diez veces seguidas sin que preguntar cambie nada.
"""

from multiagentg.domain.models import CodePrompt
from multiagentg.domain.risk import ConfirmationPolicyBase, SecurityRisk

#: El `kind` con el que el prompt aparece en la lista de ítems de la sesión. Es un
#: literal nuestro: el slice 1 no define un vocabulario de `kind`s, los trata como
#: cadena opaca y el frontend decide cómo pintar cada uno.
PROMPT_KIND = "confirm"

#: Las dos únicas respuestas que admite el formulario. Se dejan escritas aquí para
#: que el `presentation` no tenga que adivinarlas: es lo que hay que validar al
#: recoger la contestación.
CHOICES = ("approve", "reject")


def confirmation_prompt(
    *,
    policy: ConfirmationPolicyBase,
    risk: SecurityRisk,
    command: str,
    session_id: str,
    generation: str,
    request_id: str | int,
    detail: str = "",
) -> CodePrompt | None:
    """El `CodePrompt` de confirmación, o `None` si la política no lo pide.

    Args:
        policy: La política vigente de la sesión o del servidor.
        risk: El riesgo clasificado de lo que se quiere despachar.
        command: El comando, tal cual se va a ejecutar: se muestra, no se reescribe.
        session_id: La sesión a la que pertenece la pregunta.
        generation: La generación de la corriente que la pidió.
        request_id: El ítems de esa corriente al que hay que responder.
        detail: Contexto opcional para quien contesta (por qué hace falta).

    Returns:
        `CodePrompt` con `status="pending"`, o `None` si hay que pasar de largo.
    """
    if not policy.should_confirm(risk):
        return None

    return CodePrompt(
        session_id=session_id,
        generation=generation,
        request_id=request_id,
        kind=PROMPT_KIND,
        form={
            "question": f"¿Ejecutar «{command}»?",
            "command": command,
            "risk": risk.value,
            # La explicación la pone la escala, no la puerta: `description` es lo
            # que el dominio ya sabe decir del nivel, y repetirlo aquí sería tener
            # dos textos que mantener.
            "description": risk.description,
            "detail": detail,
            "choices": list(CHOICES),
        },
        raw={},
    )
