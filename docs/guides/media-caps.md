# Media caps: the limits an image must respect before the model sees it

Two paths put an image in front of a model, and both carried every byte an image
had: the vendored read tool, when an agent reads an image file, and an
attachment, when a message arrives with images in it. Neither had a limit the
user could configure — the only resize the vendored tree applied was fixed,
provider-specific and undocumented.

The caps of `media.image` close that. They are configuration (the same
`prefs.toml` the rest of the product reads, with its project layer), they are
applied on the paths named above, and they never replace the gate that
authorizes reading a file in the first place: a cap decides *which bytes* go, the
gate decides *whether* they go.

## The caps

| Knob | Default | What it does |
|---|---|---|
| `auto_resize` | `true` | What happens to an image over a limit: `true` resizes it, `false` refuses it. |
| `max_width` | `2000` | Maximum width in pixels. |
| `max_height` | `2000` | Maximum height in pixels. |
| `max_base64_bytes` | `5242880` | Maximum size of the base64 payload, the `data:` header excluded (what a provider's own limit counts). |

All four are optional and positive whole numbers; `auto_resize` is a boolean.
The aspect ratio is always kept: an image inside a 2000x2000 box fits, so a
4000x2000 image becomes 2000x1000 and a 3000x1000 one stays as it is.

## Where they live

The caps are a section of the product's own configuration, so a change is one
line and follows the rules every other knob follows:

```toml
# The state folder of the product (where 'mag doctor' says prefs.toml lives),
# for every conversation on this machine:
[media.image]
max_base64_bytes = 1048576
```

```toml
# A project's own layer, .mag/prefs.toml next to its working tree (P-120):
# what the project declares wins for the keys it names, everything else keeps
# the value of the state folder.
[media.image]
auto_resize = false
max_width = 1200
```

Writing an invalid value is refused with the reason (`media.image.max_width
debe ser entero positivo`), and a hand-edited file with a value that is not a
limit leaves the defaults in force and says so in the log, because caps that
cannot be read are not a reason to stop reading images.

## What each cap does, case by case

### The read path

An agent reading an image file gets the image the caps allow:

- **inside the caps**: the same image, byte for byte — no work is done, no
  quality is lost;
- **over the caps, `auto_resize: true`**: the image is reduced inside the box
  and then re-encoded — trying the PNG encoding and then progressively smaller
  JPEG ones — until the base64 payload fits `max_base64_bytes`. The media type
  of the result may be different from the one the file had (a big GIF can
  become a PNG or a JPEG);
- **over the caps, `auto_resize: false`, or when no encoding fits**: the read
  answers with an error observation that names the limit that was broken; no
  image reaches the model.

### Attachments

A message with images is capped before the turn runs, at the single point every
message enters through (the REST route, the interface's socket, the
OpenAI-compatible route and ACP alike):

- inside the caps: the image travels unchanged;
- over the caps with `auto_resize: true`: the conversation stores —and the model
  receives— the reduced image;
- over the caps with `auto_resize: false`: the message is refused with a 400
  (`{"error": "imagen_rechazada"}`) whose detail names the limit and carries the
  caps in force, so a client can say exactly what to change. Nothing is stored.

## Metadata and secrets

A re-encoded image is rebuilt from its pixels: EXIF, XMP and the textual chunks
of a PNG do not survive it, so a resize also drops whatever comments an image
carried. An image that needed no work keeps the bytes it came with, exactly as
before — the caps change nothing about it.

That is a side effect, not a scrubber: it is not a way to clean an image of
credentials. Secrets registered in the product are still masked by the vendored
masking, which runs after the caps on the same message or tool result.

## What the caps are not

They are processing limits, not an upload boundary and not a security control:
they apply to image payloads the product already accepts (base64 `data:` URLs
of PNG, JPEG, GIF, WebP or BMP, and anything else a tool answers with an image
inside). A non-image `data:` URL and an http address travel untouched, and so
does an image the environment cannot decode when no image codec is installed.

The caps change nothing about the gate: a read still has to be authorized, and
an attachment still goes through the product's own message hooks.

## Where it is enforced

| Concern | Code |
|---|---|
| The policy: measure a URL, resize, re-encode or refuse | `src/multiagentg/domain/media.py` |
| The caps read from configuration, and both hooks installed | `src/multiagentg/infrastructure/agent_server/media_limits.py` |
| The vendored read tool, capped through the tool resolution hook | `media_limits.install_media_limits`, called from `src/multiagentg/infrastructure/agent_server/agent_server.py` |
| The attachments, capped in the single message entry | `media_limits._messages_with_caps` (`EventService.send_message`) |
| The defaults and the validation of the section | `PREFS_DEFECTO` and `_validar_prefs` in `src/multiagentg/infrastructure/agent_server/mag_api.py` |

No vendored file is edited: both hooks are installed by the product at mount
time, on the points the vendored tree already exposes.

## Tests

| File | What it proves |
|---|---|
| `tests/multiagentg/test_media_topes.py` | Each cap: resize, reject, pass through, byte ladder, missing codec, metadata dropped |
| `tests/multiagentg/test_media_topes_config.py` | Defaults, patch, validation, project layer, a hand-edited file with a bad value |
| `tests/multiagentg/test_topes_media_vendor.py` | The caps enforced on the vendored read and on an attachment, end to end |

The images are generated inside the tests; no binary file is committed.