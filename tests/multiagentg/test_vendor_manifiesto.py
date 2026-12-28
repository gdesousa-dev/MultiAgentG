"""Los árboles vendidos commiteados son los que declaran sus manifiestos.

`vendor/openhands/MANIFEST.sha256` (servidor de agentes) y
`vendor/agent-canvas/MANIFEST.sha256` (interfaz) listan cada fichero vendido con
su sha256. Si un patrón de `.gitignore` se come una parte del árbol (pasó con
`workspace/`, que dejó fuera `sdk/workspace/` y `workspace/`), el clon limpio
no puede importar el servidor aunque el puesto que lo commiteó sí. Los hashes
se tomaron en Windows: se acepta el contenido con LF o con CRLF.

Lo que se cambia a propósito no se oculta: cada fichero parcheado, eliminado o
añadido por nosotros consta en una lista explícita de este fichero, y el test
falla tanto si un fichero listado en el manifiesto se altera o se borra sin que
esté declarado como si una declaración ya no es cierta. En la interfaz, además,
todo fichero rastreado tiene que estar en el manifiesto o declarado propio
(P-048: sin ello el manifiesto derivó sin que nadie lo viera).
"""

import hashlib
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

RAIZ = Path(__file__).resolve().parents[2]
VENDOR = RAIZ / "vendor"


class Arbol(NamedTuple):
    raiz: Path
    #: Ficheros del manifiesto cuyo contenido cambió a propósito: no se comparan.
    modificados: frozenset[str]
    #: Ficheros del manifiesto borrados a propósito: siguen en él (es el registro
    #: de lo que se vendió) pero ya no están en git.
    eliminados: frozenset[str] = frozenset()
    #: Ficheros rastreados que no vienen del manifiesto. `None`: no se exige.
    propios: frozenset[str] | None = None
    #: Carpetas enteras de ficheros propios (generados).
    prefijos_propios: tuple[str, ...] = ()


# Parches propios sobre el servidor vendido, cada uno con su test (trampa 11 de
# docs/guides/environment-and-tests.md).
PARCHEADOS = frozenset(
    {
        "sdk/utils/command.py",
        "sdk/llm/utils/telemetry.py",
        # The default profile stores take their folder when they are built, so
        # they follow `OH_PERSISTENCE_DIR`: test_profile_stores_location.py.
        "sdk/llm/llm_profile_store.py",
        "sdk/llm/provider_connection_store.py",
        "sdk/profiles/agent_profile_store.py",
        "sdk/git/cached_repo.py",
        "agent_server/skills_service.py",
        "agent_server/tool_router.py",
        "agent_server/conversation_router.py",
        "agent_server/sub_agents_router.py",
        # Servicio de automatizaciones en modo local (docs/specs/005-automations/
        # tasks-r1.md): el almacén de nube se carga al pedirlo (sin
        # google-cloud-storage ni boto3 para importar el paquete), la analítica
        # es un no-op y el despachador ejecuta por el backend, que el producto
        # registra. Cada cambio lleva su test (test_automat_vendor.py).
        "automation/backends/__init__.py",
        "automation/backends/base.py",
        "automation/dispatcher.py",
        "automation/storage/__init__.py",
        "automation/storage/file_store.py",
        "automation/storage/google_cloud.py",
        "automation/storage/local.py",
        "automation/storage/s3.py",
        "automation/telemetry.py",
        # La sonda de PowerShell espera 30 s en vez de 5 (P-104): el alias de la
        # Microsoft Store tarda más de eso en arrancar en frío en una máquina
        # cargada, y la sonda descartaba el PowerShell que sí servía, con lo que
        # la terminal se creaba con otro shell o sin ella. Su prueba es
        # test_vendor_terminal.py.
        "tools/terminal/terminal/factory.py",
        # Los presets se leen como UTF-8 explicito (P-103): con la codificacion
        # por defecto de la plataforma los caracteres propios del guion vuelven
        # manglados, el main.py empaquetado deja de ser el del producto y su
        # corrida se rechaza. Su prueba es test_automat_vendor.py.
        "automation/preset_router.py",
        # The migrations dispose of their engine: each start of the server left one
        # SQLite connection open. Its test is test_automat_vendor.py.
        "automation/migrations/env.py",
        # El estado persistido de la conversacion se lee como UTF-8 explicito
        # (P-103): con la codificacion por defecto de la plataforma, un estado
        # que lleva sus propios caracteres no se puede leer en Windows
        # (`charmap codec can't decode`) y GET de la conversacion responde 500,
        # con lo que la corrida de una automatizacion se cae al final. Su
        # prueba es test_vendor_estado_utf8.py.
        "agent_server/conversation_service.py",
        # A server that died without saying goodbye leaves the conversation
        # leased for 45 s; on Windows its dead pid was not recognised and
        # opening it answered 404 (spec 028, A028-behaviour-02). Its test is
        # test_vendor_arrendamiento.py.
        "agent_server/conversation_lease.py",
        # Closing the server interrupts the turn that is running: it asked for a
        # pause, which waits for the state the step holds, so the server stayed
        # up for as long as the agent's command ran. Its test is
        # test_vendor_humo.py.
        "agent_server/event_service.py",
        # A tool call and an event from a thread wait on threads of their own, not
        # on the default pool: a subagent may wait there for the user.
        "sdk/agent/parallel_executor.py",
        # The search pattern goes to ripgrep and grep as an operand, never as an
        # option. Its test is test_vendor_argumentos.py, which also covers
        # `sdk/git/cached_repo.py`.
        "tools/grep/impl.py",
    }
)

# Ficheros de la interfaz que cambiaron a propósito (trampa 11 de
# docs/guides/environment-and-tests.md).
CANVAS_MODIFICADOS = frozenset(
    {
        # The Notifications preference shows a desktop notification.
        "src/hooks/use-agent-notification.ts",
        # Marca «MultiAgentG», rutas y pantallas propias.
        "package.json",
        # Dependencias npm con avisos conocidos (P-101): por decisión del dueño
        # del 2026-10-01 el lock se actualiza solo en lo vulnerable y sin saltos
        # mayores (`npm audit fix` y versiones fijadas en `package.json`).
        "package-lock.json",
        # Prettier del canvas: `endOfLine: auto` para que un clon de Windows con
        # `core.autocrlf=true`, que es con el que trabajan el runner y los
        # puestos, no falle línea por línea (P-087).
        ".prettierrc.json",
        # El gate del canvas corrió prettier sobre todo el árbol (P-087).
        "src/api/README.md",
        "src/components/features/command-menu/command-menu-items.tsx",
        "src/components/features/command-menu/command-menu.tsx",
        "src/components/features/onboarding/steps/choose-agent-step.tsx",
        "src/constants/settings-nav.tsx",
        "src/hooks/use-app-title.test.tsx",
        "src/hooks/use-app-title.ts",
        "src/i18n/translation.json",
        # "Always allow" for a secret file or an outside folder (spec 043).
        "src/components/shared/buttons/conversation-confirmation-buttons.tsx",
        "src/root.tsx",
        "src/routes.ts",
        # Shows what a subagent waits to have confirmed (ADR-0087).
        "src/routes/root-layout.tsx",
        "src/routes/llm-settings.tsx",
        "src/themes/color-themes.ts",  # Sin navegador del agente: pestaña, herramienta y flag fuera (P-049).
        "src/api/agent-server-adapter.test.ts",
        "src/api/agent-server-adapter.ts",
        "src/api/canvas-ui-client-tool.ts",
        "src/components/features/conversation/conversation-tabs/conversation-tab-content/conversation-tab-content.tsx",
        "src/components/features/conversation/conversation-tabs/conversation-tabs-context-menu.tsx",
        "src/components/features/conversation/conversation-tabs/conversation-tabs.tsx",
        # Exporta la conversacion con la ruta nuestra, no con el EventService del
        # vendor (PC-09, spec 006 r3).
        "src/components/features/conversation/transcript-export-modal.tsx",
        "src/contexts/conversation-websocket-context.tsx",
        "src/lib/index.ts",
        "src/mocks/settings-handlers.ts",
        "src/services/canvas-ui.ts",
        "src/stores/conversation-store.ts",
        "src/types/agent-server/type-guards.ts",
        "src/utils/conversation-local-storage.ts",
        # Sin telemetría a terceros: con ella apagada el canvas no pregunta por
        # el consentimiento ni ofrece activarla (`isTelemetryOptedOut`).
        "src/components/features/analytics/telemetry-consent-banner.tsx",
        "src/routes/app-settings.tsx",
        "src/services/telemetry.ts",
        # Sin consultas a terceros: el canvas no pregunta al registro de npm
        # cuál es su última versión; las actualizaciones las gestiona el
        # instalador del producto.
        "src/api/agent-canvas-updates.test.ts",
        "src/api/agent-canvas-updates.ts",
        # Sin imágenes ni tipografías de terceros: los logos remotos del
        # catálogo MCP y Google Fonts no se piden nunca.
        "src/components/features/mcp-logo-badge.tsx",
        "src/index.css",
        # Servicio de automatizaciones montado en el servidor (docs/specs/
        # 005-automations/tasks-r1.md): la interfaz lo ofrece (`hasAutomationInterface()`
        # y su puerta `AUTOMATIONS_SERVICE_PRESENT`) y la lista «Getting started»
        # propone programar tareas pero no unirse a la comunidad de Slack.
        "src/components/features/sidebar/sidebar-onboarding-checklist.constants.ts",
        "src/components/features/sidebar/sidebar-rail-body.tsx",
        "src/components/features/sidebar/use-sidebar-onboarding-checklist.ts",
        "src/hooks/query/use-automation-health.ts",
        "src/hooks/query/use-automation-sdk-version.ts",
        "src/hooks/query/use-automations.ts",
        "src/hooks/use-sync-automation-telemetry-consent.ts",
        "src/manifests/automation-interface.ts",
        # CSS propio: la escala de grises, los temas y los alias de color de
        # Tailwind (P-087: prettier corrió sobre todo el árbol).
        "src/tailwind.css",
        # Skills públicas del catálogo de @openhands/extensions encapsuladas,
        # validadas y adaptadas (P-050, P-085): el manifiesto que las describe,
        # la adaptación de las capacidades retiradas y el generador del build.
        "vite.config.ts",
        "src/api/skills-service.ts",
    }
)

# Ficheros de la interfaz que se vendieron y se quitaron a propósito: el
# navegador del agente (P-049).
CANVAS_ELIMINADOS = frozenset(
    {
        "src/components/browser/index.ts",
        "src/components/features/browser/browser-chrome-bar.tsx",
        "src/components/features/browser/browser-snapshot.tsx",
        "src/components/features/browser/browser.tsx",
        "src/components/features/browser/empty-browser-message.tsx",
        "src/routes/browser-tab.tsx",
        "src/stores/browser-store.ts",
    }
)

# Ficheros de la interfaz que son nuestros: no vienen del manifiesto.
CANVAS_PROPIOS = frozenset(
    {
        "LICENSE",
        "MANIFEST.sha256",
        # El manifiesto de skills lo reescribe el build, así que su formato lo
        # fija el generador y no el gate de prettier (P-050).
        ".prettierignore",
        # Pantallas propias y sus tests.
        "src/api/mag-confirmaciones.ts",
        "src/hooks/query/use-confirmaciones.ts",
        "src/hooks/query/use-preguntar.test.tsx",
        "src/routes/mag-api.test.ts",
        "src/routes/mag-automatizaciones.test.tsx",
        "src/routes/mag-automatizaciones.tsx",
        "src/routes/mag-api.ts",
        "src/routes/mag-brains.test.tsx",
        "src/routes/mag-brains.tsx",
        "src/routes/mag-confirmaciones.test.tsx",
        "src/routes/mag-confirmaciones.tsx",
        "src/routes/mag-preferences.test.tsx",
        "src/hooks/use-agent-notification.test.ts",
        "src/routes/mag-preferences.tsx",
        "src/routes/mag-subagent-asks.test.tsx",
        "src/routes/mag-subagent-asks.tsx",
        "src/routes/mag-shortcuts.ts",
        # Soporte de la suite de vitest.
        "__mocks__/zustand.ts",
        "test-utils.tsx",
        "vitest.setup.ts",
        # Tests de lo que se quitó o se cambió (P-049).
        "src/api/canvas-ui-client-tool.test.ts",
        "src/components/features/conversation/conversation-tabs/conversation-tabs.test.tsx",
        "src/services/canvas-ui.test.ts",
        # Test de la exportacion contra nuestra ruta (PC-09, spec 006 r3).
        "src/components/features/conversation/transcript-export-modal.test.tsx",
        # Independent decoder of the pairing QR matrix (spec 038): reads the
        # production fixture at the repository root with jsQR, dev-only.
        "src/fixtures/pair-qr/pair-qr.test.ts",
        "src/utils/conversation-local-storage.test.ts",
        # Tests de la telemetría apagada.
        "src/components/features/analytics/telemetry-consent-banner.test.tsx",
        "src/components/features/mcp-logo-badge.test.tsx",
        "src/services/telemetry-opted-out.test.ts",
        # Test de la puerta de las automatizaciones y de la lista de bienvenida.
        "src/hooks/query/automation-con-servicio.test.tsx",
        # Traducciones reales para los tests de las pantallas mag-* y el test
        # que vigila que no vuelva un literal sin traducir (P-087).
        "src/routes/mag-literales.test.ts",
        "src/routes/mag-test-i18n.ts",
        # Generado por `npm run make-i18n`; los locales los vigila
        # test_vendor_canvas_i18n.py.
        "src/i18n/declaration.ts",
        # Skills públicas encapsuladas y adaptadas (P-050, P-085): su manifiesto,
        # la adaptación de las capacidades que este producto no ofrece, el
        # generador del build y sus pruebas.
        "scripts/build-public-skills-manifest.ts",
        "src/api/skill-adapters.ts",
        "src/api/skill-adapters.test.ts",
        "src/api/public-skills-manifest.ts",
        "src/api/public-skills-manifest.test.ts",
        "src/manifests/public-skills-manifest.json",
    }
)

ARBOLES = {
    "openhands": Arbol(raiz=VENDOR / "openhands", modificados=PARCHEADOS),
    "agent-canvas": Arbol(
        raiz=VENDOR / "agent-canvas",
        modificados=CANVAS_MODIFICADOS,
        eliminados=CANVAS_ELIMINADOS,
        propios=CANVAS_PROPIOS,
        prefijos_propios=("public/locales/",),
    ),
}


def _entradas(raiz: Path) -> dict[str, str]:
    entradas = {}
    for linea in (raiz / "MANIFEST.sha256").read_text(encoding="utf-8").splitlines():
        if not linea.strip() or linea.startswith("#"):
            continue
        digest, ruta = linea.split("  ", 1)
        if "__pycache__" not in ruta:
            entradas[ruta] = digest
    return entradas


def _rastreados(raiz: Path) -> set[str]:
    carpeta = raiz.relative_to(RAIZ).as_posix()
    salida = subprocess.run(
        ["git", "ls-files", "-z", carpeta],
        cwd=RAIZ,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    prefijo = carpeta + "/"
    return {r[len(prefijo) :] for r in salida.split("\0") if r}


def _coincide(datos: bytes, digest: str) -> bool:
    """El hash del manifiesto es el del contenido tal cual, en LF o en CRLF."""
    lf = datos.replace(b"\r\n", b"\n")
    variantes = {
        hashlib.sha256(v).hexdigest() for v in (datos, lf, lf.replace(b"\n", b"\r\n"))
    }
    return digest in variantes


def sin_git(arbol: Arbol, entradas: dict[str, str], rastreados: set[str]) -> list[str]:
    """Ficheros del manifiesto que git no tiene (salvo los eliminados a propósito)."""
    return sorted(set(entradas) - rastreados - arbol.eliminados)


def hash_distinto(
    arbol: Arbol, entradas: dict[str, str], rastreados: set[str]
) -> list[str]:
    """Ficheros del manifiesto, presentes, cuyo contenido no es el suyo."""
    distintos = []
    for ruta, digest in entradas.items():
        if ruta in arbol.modificados or ruta not in rastreados:
            continue
        fichero = arbol.raiz / ruta
        if not fichero.is_file() or not _coincide(fichero.read_bytes(), digest):
            distintos.append(ruta)
    return sorted(distintos)


def declaraciones_falsas(
    arbol: Arbol, entradas: dict[str, str], rastreados: set[str]
) -> list[str]:
    """Declaraciones de excepción que ya no son ciertas: hay que quitarlas."""
    falsas = []
    for ruta in sorted(arbol.modificados):
        if ruta not in entradas:
            falsas.append(f"{ruta}: modificado, pero no consta en el manifiesto")
        elif ruta not in rastreados:
            falsas.append(f"{ruta}: modificado, pero git no lo tiene (¿eliminado?)")
        elif _coincide((arbol.raiz / ruta).read_bytes(), entradas[ruta]):
            falsas.append(f"{ruta}: modificado, pero coincide con el manifiesto")
    for ruta in sorted(arbol.eliminados):
        if ruta not in entradas:
            falsas.append(f"{ruta}: eliminado, pero no consta en el manifiesto")
        if ruta in rastreados:
            falsas.append(f"{ruta}: eliminado, pero git lo sigue teniendo")
    for ruta in sorted(arbol.propios or ()):
        if ruta in entradas:
            falsas.append(f"{ruta}: propio, pero consta en el manifiesto")
        if ruta not in rastreados:
            falsas.append(f"{ruta}: propio, pero git no lo tiene")
    return falsas


def sin_declarar(
    arbol: Arbol, entradas: dict[str, str], rastreados: set[str]
) -> list[str]:
    """Ficheros rastreados que ni vienen del manifiesto ni se declaran propios."""
    if arbol.propios is None:
        return []
    return sorted(
        ruta
        for ruta in rastreados - set(entradas)
        if ruta not in arbol.propios and not ruta.startswith(arbol.prefijos_propios)
    )


@pytest.fixture(params=sorted(ARBOLES))
def arbol_real(request) -> tuple[Arbol, dict[str, str], set[str]]:
    arbol = ARBOLES[request.param]
    return arbol, _entradas(arbol.raiz), _rastreados(arbol.raiz)


def test_cada_fichero_del_manifiesto_esta_en_git(arbol_real):
    assert sin_git(*arbol_real) == []


def test_cada_fichero_coincide_con_su_hash(arbol_real):
    assert hash_distinto(*arbol_real) == []


def test_las_excepciones_declaradas_son_ciertas(arbol_real):
    assert declaraciones_falsas(*arbol_real) == []


def test_todo_fichero_rastreado_esta_en_el_manifiesto_o_declarado_propio(arbol_real):
    assert sin_declarar(*arbol_real) == []


def test_la_interfaz_declara_sus_propios_ficheros():
    assert ARBOLES["agent-canvas"].propios is not None


# El detector, sobre un árbol de juguete: sin git y sin tocar el real.


@pytest.fixture
def juguete(tmp_path: Path) -> tuple[Path, dict[str, str], set[str]]:
    contenidos = {
        "a.txt": b"uno\ndos\n",
        "b.txt": b"tres\n",
        "c.bin": b"\x00\r\n\xff\r\n",
    }
    for ruta, datos in contenidos.items():
        (tmp_path / ruta).write_bytes(datos)
    entradas = {r: hashlib.sha256(d).hexdigest() for r, d in contenidos.items()}
    return tmp_path, entradas, set(contenidos)


def test_un_arbol_intacto_no_da_problemas(juguete):
    raiz, entradas, rastreados = juguete
    arbol = Arbol(raiz=raiz, modificados=frozenset(), propios=frozenset())
    assert sin_git(arbol, entradas, rastreados) == []
    assert hash_distinto(arbol, entradas, rastreados) == []
    assert declaraciones_falsas(arbol, entradas, rastreados) == []
    assert sin_declarar(arbol, entradas, rastreados) == []


def test_un_fichero_alterado_se_detecta(juguete):
    raiz, entradas, rastreados = juguete
    (raiz / "b.txt").write_bytes(b"tres y medio\n")
    arbol = Arbol(raiz=raiz, modificados=frozenset())
    assert hash_distinto(arbol, entradas, rastreados) == ["b.txt"]


def test_un_fichero_borrado_del_disco_se_detecta(juguete):
    raiz, entradas, rastreados = juguete
    (raiz / "a.txt").unlink()
    arbol = Arbol(raiz=raiz, modificados=frozenset())
    assert hash_distinto(arbol, entradas, rastreados) == ["a.txt"]


def test_un_fichero_que_git_no_tiene_se_detecta(juguete):
    raiz, entradas, rastreados = juguete
    rastreados.discard("b.txt")
    arbol = Arbol(raiz=raiz, modificados=frozenset())
    assert sin_git(arbol, entradas, rastreados) == ["b.txt"]


def test_se_acepta_el_contenido_con_crlf_y_con_lf(juguete):
    raiz, entradas, rastreados = juguete
    (raiz / "a.txt").write_bytes(b"uno\r\ndos\r\n")
    arbol = Arbol(raiz=raiz, modificados=frozenset())
    assert hash_distinto(arbol, entradas, rastreados) == []
    entradas["a.txt"] = hashlib.sha256(b"uno\r\ndos\r\n").hexdigest()
    (raiz / "a.txt").write_bytes(b"uno\ndos\n")
    assert hash_distinto(arbol, entradas, rastreados) == []


def test_un_binario_con_crlf_dentro_se_compara_tal_cual(juguete):
    raiz, entradas, rastreados = juguete
    arbol = Arbol(raiz=raiz, modificados=frozenset())
    assert hash_distinto(arbol, entradas, rastreados) == []
    (raiz / "c.bin").write_bytes(b"\x00\r\n\xfe\r\n")
    assert hash_distinto(arbol, entradas, rastreados) == ["c.bin"]


def test_lo_declarado_modificado_no_se_compara_pero_no_puede_estar_intacto(juguete):
    raiz, entradas, rastreados = juguete
    arbol = Arbol(raiz=raiz, modificados=frozenset({"b.txt"}))
    (raiz / "b.txt").write_bytes(b"tres y medio\n")
    assert hash_distinto(arbol, entradas, rastreados) == []
    assert declaraciones_falsas(arbol, entradas, rastreados) == []
    (raiz / "b.txt").write_bytes(b"tres\n")
    assert declaraciones_falsas(arbol, entradas, rastreados) == [
        "b.txt: modificado, pero coincide con el manifiesto"
    ]


def test_una_declaracion_de_modificado_sobre_un_fichero_desconocido_o_perdido(juguete):
    raiz, entradas, rastreados = juguete
    rastreados.discard("a.txt")
    arbol = Arbol(raiz=raiz, modificados=frozenset({"a.txt", "z.txt"}))
    assert declaraciones_falsas(arbol, entradas, rastreados) == [
        "a.txt: modificado, pero git no lo tiene (¿eliminado?)",
        "z.txt: modificado, pero no consta en el manifiesto",
    ]


def test_lo_eliminado_a_proposito_es_lo_unico_que_puede_faltar_en_git(juguete):
    raiz, entradas, rastreados = juguete
    rastreados.discard("b.txt")
    (raiz / "b.txt").unlink()
    arbol = Arbol(raiz=raiz, modificados=frozenset(), eliminados=frozenset({"b.txt"}))
    assert sin_git(arbol, entradas, rastreados) == []
    assert declaraciones_falsas(arbol, entradas, rastreados) == []
    rastreados.add("b.txt")
    assert declaraciones_falsas(arbol, entradas, rastreados) == [
        "b.txt: eliminado, pero git lo sigue teniendo"
    ]


def test_un_fichero_nuevo_hay_que_declararlo_propio(juguete):
    raiz, entradas, rastreados = juguete
    rastreados |= {"mio.ts", "generado/x.json"}
    arbol = Arbol(raiz=raiz, modificados=frozenset(), propios=frozenset())
    assert sin_declarar(arbol, entradas, rastreados) == ["generado/x.json", "mio.ts"]
    arbol = Arbol(
        raiz=raiz,
        modificados=frozenset(),
        propios=frozenset({"mio.ts"}),
        prefijos_propios=("generado/",),
    )
    assert sin_declarar(arbol, entradas, rastreados) == []


def test_un_propio_que_ya_no_existe_o_que_consta_en_el_manifiesto_es_falso(juguete):
    raiz, entradas, rastreados = juguete
    arbol = Arbol(
        raiz=raiz, modificados=frozenset(), propios=frozenset({"fantasma.ts", "a.txt"})
    )
    assert declaraciones_falsas(arbol, entradas, rastreados) == [
        "a.txt: propio, pero consta en el manifiesto",
        "fantasma.ts: propio, pero git no lo tiene",
    ]
