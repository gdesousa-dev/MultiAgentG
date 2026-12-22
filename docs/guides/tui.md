# The terminal interface: the theme it draws with, and the keys it answers to

`mag tui` draws in a terminal the same product the interface draws in a browser,
over the same server: the conversations, the message box and the confirmation
tray are routes the server already raises, and nothing here executes anything.
That part of the screen is the server's. Two things on it are the terminal's
own and are configuration, not code: **the theme** it is drawn with and **the
keybind map** it answers to. Both live in `prefs.toml`, the one file all of the
product's configuration lives in ([the schema](config-schema.md)), and both are
read with the product's own reader —the same one the gate, the caps and the
interface's Preferences sections read and write— so there is one meaning for
`appearance.theme` and for `shortcuts.*` in the whole product, and no second
configuration file and no second reader.

## Where they are declared

```toml
# The state folder (the one `mag doctor` says prefs.toml lives in), and/or a
# project's own layer, .mag/prefs.toml next to its working tree (P-120).

[appearance]
theme = "light"            # dark | light | auto

[shortcuts]
command_menu = "ctrl+j"    # opens the command menu
toggle_theme = "alt+t"     # toggles the palette in force
```

Read with a working directory —the `--repo` the terminal opens with— a project's
own layer wins per key, exactly as it does for every other key: a theme declared
for a project governs that project's terminal, and the state folder keeps what
the project does not name. A value outside its closed list is refused by the
schema with its reason (`theme debe ser dark, light o auto`); the terminal never
invents one.

Both are read **once, when the terminal opens**. A key the terminal is already
listening on cannot be re-keyed in the middle of a turn, and a map read again on
every refresh would leave a key half-bound while a conversation is being
answered. A `prefs.toml` that cannot be parsed leaves the defaults in force with
a line on the screen instead of closing the terminal: the terminal's own
configuration has to survive what a file says, the same side the terminal
plugins list takes.

## The theme

What the declaration says is what the screen is drawn with:

| `appearance.theme` | Palette the screen uses |
|---|---|
| `dark` | the dark palette |
| `light` | the light palette |
| `auto` | the terminal's own background |

`auto` is the terminal's own palette, decided the way the interface decides the
system's light/dark preference: a terminal says its background in `COLORFGBG`
(`foreground;background`, the long-standing convention), and a light background
there gives the light palette. A terminal that says nothing keeps the dark
palette, which is the product's own default. Nothing is written back: a toggle
inside a conversation changes the palette in force for that run and nothing
else.

## The keybind map

The map is the `shortcuts` section, and the schema publishes which actions it
carries —a consumer walks the published actions instead of guessing names—. The
terminal binds each one to its own equivalent, with the combo the map declares:

| Action of the map | What the terminal runs |
|---|---|
| `command_menu` | opens the command menu of the screen |
| `toggle_theme` | toggles the palette in force |

Two rules, both from what a keybind map means:

- **the combo is the configuration's.** A combo the terminal already binds is
  left alone: the map may re-key an action and it cannot unset one a
  conversation needs in the middle of a turn. The framework adds a key of its
  own for the command menu; when the map names a combo for it, that key is
  replaced, so there is ONE key for the menu and it is the configuration's;
- **an action the schema does not publish is ignored.** The map is a contract
  and not "whatever keys the file has", so a name this revision does not know is
  not bound to nothing: an unknown action must not look like a key that works.

The keys the terminal answers to that the map does not declare —send, open a
conversation, approve, deny, the number keys of a question— are the ones a chat
in a terminal has always had, and they are unchanged. When the schema publishes
an action for them, this is the table it joins.

## What the terminal does not do

- it does not write configuration: the Preferences sections of the interface
  write `prefs.toml`, and the screen changes its palette for the run it is in;
- it does not read the map from the server: the map is the machine's own
  configuration, so a server that runs somewhere else, or one that does not
  answer, leaves the terminal with the map its own state folder declares;
- it does not add a second server, a second transport or a second reader.