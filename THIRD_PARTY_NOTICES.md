# Third-party notices

This project includes third-party code under its original licenses. This
file gathers the copyright notices and the licenses that those licenses require
to be kept. The files of `src/` with modified third-party code carry, in
their first two lines, the holder, the license and the modification note.

## MIT License

| Holder | Where |
|---|---|
| All-Hands-AI (OpenHands contributors) | `vendor/openhands/` (with `vendor/openhands/automation/`, the automation service, which carries its own `LICENSE`) and `vendor/agent-canvas/` (each with its original `LICENSE`) and modified portions in `src/multiagentg/` |
| Ali Khokhar | modified portions in `src/multiagentg/` |
| Kazuhiko Arase (the JavaScript QR library that `qrcode` ports) | notice kept inside `qrcode` 8.2's own `LICENSE` |

```
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

`qrcode` 8.2 also carries this notice of the JavaScript library it ports, kept
here because the MIT license above requires it to be reproduced:

```
#Ported from the Javascript library by Sam Curren
#
#QRCode for Javascript
#http://d-project.googlecode.com/svn/trunk/misc/qrcode/js/qrcode.js
#
#Copyright (c) 2009 Kazuhiko Arase
#
#URL: http://www.d-project.com/
#
#Licensed under the MIT license:
#   http://www.opensource.org/licenses/mit-license.php
```

## Apache-2.0 License

| Holder | Where |
|---|---|
| Aider-AI | modified portions in `src/multiagentg/application/patching/` and `src/multiagentg/application/repomap/` |
| jsQR contributors (Cosmo Wolfe and Jeff Nelson) | `jsqr` 1.4.0, dev-only independent decoder of the pairing QR in `vendor/agent-canvas/src/fixtures/pair-qr/` |

The affected files are modified from the original and say so in
their header. The full text of the license is in
[`LICENSES/Apache-2.0.txt`](LICENSES/Apache-2.0.txt).

## BSD-3-Clause License

| Holder | Where |
|---|---|
| Lincoln Loop | `qrcode` 8.2, the terminal QR of the pairing link |

The full text of the license is in
[`LICENSES/BSD-3-Clause.txt`](LICENSES/BSD-3-Clause.txt).

## tree-sitter query definitions

The `.scm` files of `src/multiagentg/application/repomap/queries/` come
from third-party repositories; their `README.md` says where to look up the license
of each one.

## Trademarks

"Claude" and "Claude Code" are trademarks of Anthropic. This project is not
affiliated with or endorsed by Anthropic.
