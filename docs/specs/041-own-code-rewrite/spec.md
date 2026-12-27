# Spec 041 · Own code for the modules that carry a third-party notice

- **Status:** r1 merged into the migration branch and audited; r2 developed (2026-12-27), pending its audit. Written from the behaviour measured on `0849624e` (version 6.2.233)
- **Approval:** pending (orchestrator, under ADR-0078)
- **Topic:** new implementations of sixteen modules and of the tag queries, so that their notices can go.
- **Decisions:** the owner, 2026-12-26: «la idea es que termine siendo todo codigo propio», «se escribe parte por parte». Uses ADR-0001, ADR-0002, ADR-0008, ADR-0009, ADR-0013 and ADR-0026. Creates none.
- **Design:** none; each task chooses its own internal structure.
- **Depends on:** `feat/hosted-ci`.

## Revisions

| Rev | Date | What it delivers | Tasks | Status |
|---|---|---|---|---|
| r1 | 2026-12-26 | The modules and queries below, and the notices removed | `tasks-r1.md` | developed and audited (`fix/041-audit`, `43503b64`) |
| r2 | 2026-12-26 | The two check scripts, three test files, and a new design of the domain records and ports (section "Revision 2") | `tasks-r2.md` | developed, pending its audit |

## The clean-room rule

The person or agent who writes the new code works from this spec, the callers and the tests. They must
not have read, and must not read, any of these:

1. **The originals**, under `src/multiagentg/`:
   `application/patching/{replace,patch}.py`, `application/repomap/{repomap,important}.py`,
   `application/repomap/queries/*`, `domain/commands/{shell,views}.py`, `domain/risk/{policy,risk}.py`,
   `domain/{failures,harness,models}.py`, `infrastructure/api/security.py`,
   `infrastructure/runner/{lock,registry,spawn}.py`, `infrastructure/store/sqlite.py`.
2. **Their git history**: no `git show`, `git log -p`, `git diff`, `git blame` or `git grep <revision>` on them.
3. **Other copies**: other worktrees, `tests/fixtures/grammars/`, the installed `multiagentg` package,
   everything in `vendor/openhands/sdk/security/` and `vendor/openhands/tools/apply_patch/`, any `tags.scm`
   file shipped in `site-packages`, and any web page or package that publishes such code.

How to comply:

- Delete the original **first**, with `git rm` and without opening it. Only then create the new file. Tests, `ruff`
  and `ty` run only after that, because their tracebacks and diagnostics print source lines.
- Commit with `git commit -q` and check with `git status --short` or `git diff --stat`; a full diff shows the removed text.
- Names in this spec are the interface. Every other name, helper, order of steps, comment and message is the author's.
- If the spec is not enough, ask the orchestrator for a missing **requirement**. The answer is behaviour, never code.
  The answer is added to this spec.
- The task report states that none of the sources above was read. An author who did read one stops and reports it; another
  author takes the task. The author of this spec has read the originals and must not implement it.
- The auditor compares old and new after the delivery, and reports only file, line and requirement.

## Rules for every module

- **G1.** The path, names and signatures given here stay, so no caller changes. A name in the old `__all__` that this spec lists as
  *droppable* has no caller and may go, from the package's `__init__.py` too.
- **G2.** The tests of the module pass: the existing ones and its `tests/multiagentg/test_contract_*.py`. Those contract tests may be extended but not weakened.
- **G3.** Wording is free unless this spec quotes it. Quoted words are read by tests, clients or the model.
- **G4.** Python 3.14, English comments, no suppression comments, no `from __future__ import annotations`, the layer unchanged, no new dependency.
- **G5.** The new file has no notice in its header. The test that demanded one is removed in the same commit (see the tasks).
- **G6.** "Defects not to carry" lists what the measured code does wrong. The new code does what is written there, with a new test, red against the measured behaviour described.

---

## A. `application/patching/replace.py`: search/replace blocks

Pure text, standard library only (a test checks the imports). Callers: `patching/__init__.py` and, through it, `application/bench/checks.py`.

| Name | Signature |
|---|---|
| `DEFAULT_FENCE` | `tuple[str, str]`: three backticks, twice |
| `replace_most_similar_chunk` | `(whole: str, part: str, replace: str) -> str \| None` |
| `strip_quoted_wrapping` | `(res: str, fname: str \| None = None, fence=DEFAULT_FENCE) -> str` |
| `find_original_update_blocks` | `(content: str, fence=DEFAULT_FENCE, valid_fnames: list[str] \| None = None) -> Iterator[tuple]` |
| `find_similar_lines` | `(search_lines: str, content_lines: str, threshold: float = 0.6) -> str` |

**A1 · Applying.** `replace_most_similar_chunk` finds the lines of `part` in `whole` and returns the whole text with them replaced, or `None` when they are not found. It never guesses by similarity: nearly equal text is not found.
- The three texts are treated as whole lines: a missing final newline is supplied, so the result ends in a newline.
- Only the first place that matches changes.
- Tolerances, from the strictest to the loosest, each used only if the previous ones find nothing:
  1. exact lines;
  2. indentation: the excess common to all non-blank lines of `part` and `replace` is ignored; then every non-blank line may lack the same leading text, which is put back on every non-blank line of the replacement. Different missing text on different lines is no match. Blank lines neither count nor receive indentation. So a block indented more than the file is not found when a line of its replacement lacks that excess: the result would have the wrong indentation;
  3. one spurious blank first line in `part`, when it has more than two lines; 1 and 2 are tried again without it;
  4. elision: a line with only `...` (indentation allowed) stands for unchanged text. `part` and `replace` must have the same number of them, written identically. Each piece between them must occur exactly once in the text and is replaced there; a piece that is empty in `part` and not in `replace` is appended at the end. Anything else is "not found", not an exception.

**A2 · Unwrapping.** `strip_quoted_wrapping` removes a first line that ends with the base name of `fname`, then the first and last lines when they start with the opening and closing fence (a language after the fence is fine). An opening fence without its closing one stays. The result ends in a newline. Empty text stays empty.

**A3 · Reading blocks.** `find_original_update_blocks` walks a model's message and yields, lazily and in order:
- `(filename, search_text, replace_text)` per block, both texts with their newlines;
- `(None, body)` per fenced block of a shell language (`bash`, `sh`, `shell`, `cmd`, `batch`, `powershell`, `ps1`, `zsh`, `fish`, `ksh`, `csh`, `tcsh`), unless a search marker comes within its next two lines. A missing closing fence ends at the end of the text. Other fences are skipped.

Markers stand alone on their line and are five to nine signs long: `<` followed by ` SEARCH` (a trailing `>` is tolerated), `=`, and `>` followed by ` REPLACE`. A second divider also closes the block.

**A4 · The name of a block** is looked for in the three lines before the marker, from the nearest backwards, going past a line only while it is a fence. Decoration is removed: leading `#`, a final `:`, surrounding backticks or asterisks, and the fence itself when a name with `.` or `/` is glued to it. `...` is not a name. Among the candidates the choice is: one equal to a name in `valid_fnames`; one equal to the base name of a valid name (the valid name is returned); one nearly equal to a valid name (`difflib`, cutoff 0.8; the valid name is returned); one that contains a dot; the first. When the search part is empty the file is new, and `valid_fnames` is not consulted. Without candidates, the previous block's name is used.

**A5 · Malformed blocks**, those with a marker in the wrong part included, raise `ValueError` when reached; earlier blocks have already been yielded. The message starts with the text read so far and ends with the reason: ``Expected `=======` ``, ``Expected `>>>>>>> REPLACE` `` or `Bad/missing filename`.

**A6 · The hint.** `find_similar_lines` compares `search_lines` with every window of the same number of lines, by the ratio of equal lines (`difflib.SequenceMatcher` over the lists of lines), and takes the best, the earliest among equals. Below `threshold`, or with nothing in common even at threshold 0 or less, it returns `""`. If first and last lines are equal to the searched ones it returns the window; otherwise the window with five more lines on each side, within the text. Lines are joined with newlines, without a final one.

**Defects not to carry**
- **A-D1.** Deleting the whole content (`("a\n", "a\n", "")`) answered `None`. It must return `""`.
- **A-D2.** A block that starts right after another's closing marker took that marker, `>>>>>>> REPLACE`, as its filename. A marker line is never a name: the previous block's name is used.

## B. `application/patching/patch.py`: the `*** Begin Patch` format

Callers: `patching/__init__.py`, `infrastructure/agent_server/gate_ejecucion.py` (`patch_paths`) and `infrastructure/agent_server/patch_tool.py`, whose `_DESCRIPTION` documents the format for the model. The engine does no I/O of its own.

| Name | Shape |
|---|---|
| `DiffError` | subclass of `ValueError`: every refusal of a patch |
| `ActionType` | string enum: `ADD="add"`, `DELETE="delete"`, `UPDATE="update"` |
| `FileChange` | pydantic model: `type`, `old_content`, `new_content`, `move_path`, the last three `str \| None = None` |
| `Commit` | pydantic model: `changes: dict[str, FileChange]`, empty by default, in patch order |
| `Patch` | has `actions`, a dict keyed by path, in patch order; the values are the author's |
| `identify_files_needed` | `(text: str) -> list[str]`: paths of update and delete headers, no repeats, any order |
| `patch_paths` | `(text: str) -> tuple[str, ...]`: every path a header or a `*** Move to:` names, in order, even in a text that is not a valid patch |
| `text_to_patch` | `(text: str, orig: dict[str, str]) -> tuple[Patch, int]`: parse and place, no I/O; the integer is the fuzz |
| `process_patch` | `(text, open_fn: Callable[[str], str], write_fn: Callable[[str, str], None], remove_fn: Callable[[str], None]) -> tuple[str, int, Commit]` |

Droppable: `Chunk`, `Parser`, `PatchAction`, `apply_commit`, `assemble_changes`, `find_context`, `find_context_core`, `load_files`, `patch_to_commit`, `peek_next_section`.

**B1 · Envelope.** The text starts with `*** Begin Patch` at its first character and its last line is `*** End Patch`; white space after it is ignored. Otherwise `DiffError`; the message for a missing start contains `Begin Patch`. An empty patch is valid.

**B2 · Sections**, any number, **one per file**: two sections that name one file, as source or as destination of a move, are refused.
So a swap, a chain of moves and two moves to one place take several patches; otherwise the text of a file would be lost in silence.
The engine compares the paths normalized (`a` and `./a` are one); the door compares the files (letter case, links, hard links).

- `*** Add File: P`: every following line starts with `+`; the content is those lines joined with newlines, **without** a final newline. No lines means an empty file. An existing file is replaced.
- `*** Delete File: P`.
- `*** Update File: P`, optionally followed by `*** Move to: Q`, then hunks. With no hunks the content does not change, so a move is a plain rename. `Q` must be relative and have no `..` component (`Invalid move path`).

**B2b · One reader of paths.** The path of a header is the rest of its line without the spaces and tabs at its end, and nothing
else is removed. The execution gate, the undo history and the formatter take the paths of a patch from `patch_paths`, never from a
reading of their own. A path that starts or ends with any other white space, or holds a control character or a line or paragraph
separator, is refused with `DiffError`; so a patch with CRLF line ends is refused too.

What those paths mean is not this engine's business: the gate reduces the spellings of one file (`./x`, `x.`, `x::$DATA`…) in one
place for every file tool, `formas_canonicas` in `application/gate_rutas.py`.

**B3 · Hunks.** A hunk starts with `@@` or `@@ TEXT`; the first of a section may omit it. Its lines start with a space (context), `-` (removed) or `+` (added); an empty line is empty context. `*** End of File` after a hunk ties it to the end of the file. A hunk without lines, or a line with any other start, is refused.

**B4 · Placement.** Files are split at `\n`, so the text after the last newline is a line too. Hunks are placed in order, each searched for after the end of the previous one, as its context and removed lines together, and the first match wins. `@@ TEXT` first moves the search past the next line equal to TEXT, unless one was already passed; a TEXT that is not found is ignored. A hunk with only added lines goes where the search stands; tied to the end of the file, it goes after the last line and before its final newline. Added lines go exactly where they are written among context and removed lines.

**B5 · Fuzz** adds up what had to be forgiven: 0 for exact lines, 1 when only trailing white space differs, 100 when surrounding white space differs, 1 for a TEXT found only without surrounding white space, and 10000 for an end-of-file hunk that is not at the end. Exact beats trailing, and trailing beats surrounding, over the whole remaining file. Context lines keep the file's own text.

**B6 · Nothing half done.** Reading, parsing and placing the whole patch, and refusing sections that share a file, come before the first write. A refused patch calls neither `write_fn` nor `remove_fn`. Then the changes happen in patch order; a move writes the destination and then removes the source. The message returned is `Done!`.

**B6b · The door** (`patching/disk.py`, behind `apply_patch`) carries the commit out: all of it, or nothing.
- Before the first write it encodes every text and checks every destination: inside the workspace, not a folder, below folders and
  not files, writable, and with a name that Windows keeps when it runs there (`NUL`, `x.` and `x:s` are refused on Windows only).
- If the disk fails even so, it undoes what it had done and raises `DiffError`, which says that every file is as it was, or names
  those that could not be put back.
- Deleting or moving a link removes the link, never the file it points to. A move onto another name of the same file (a hard link,
  another letter case) leaves one file, with the new name.
- A file whose lines all end in CRLF is matched as if they ended in LF and keeps CRLF, in the added lines too. In a file with both
  kinds only the lines written change. A new file has the LF of the patch.
- A file that is not UTF-8 is refused.

**B7 · Commit.** Keyed by the path of the header. Update: old and new content, and `move_path` when moved (falsy otherwise). Add: only the new content. Delete: only the old content.

**B8 · Errors** name the culprit: the path, the line or the context that was not found. Quoted: `Invalid Context`, `Invalid EOF Context`, `Missing File` (also when `open_fn` raises `FileNotFoundError`), `Invalid move path`. Exceptions of `open_fn` that are not `FileNotFoundError` pass through.

**Defects not to carry**
- **B-D1.** `*** Move to:` with the file's own path wrote the file and then **deleted** it. It must behave as an update without a move.

## C. `application/repomap/repomap.py`: the map of a repository

Callers: `repomap/__init__.py`, `infrastructure/repomap/cache.py` (imports `Tag`) and the tests; no production code asks for a map yet. Uses the ports of `sources.py` (own code, may be read), `grep_ast`, `tree_sitter`, `networkx` and `pygments`. It may not import `sqlite3`, network or temporary-file modules (a test checks it).

| Name | Shape |
|---|---|
| `Tag` | named tuple `(rel_fname, fname, line, name, kind)`; the cache writes and rebuilds it by position |
| `find_src_files` | `(directory: str) -> list[str]`: every file below, any type; a path that is not a directory comes back alone |
| `get_scm_fname` | `(lang: str)`: path of `queries/<lang>-tags.scm` in the package, or `None` |
| `UPDATING_REPO_MAP_MESSAGE` | `str`, exported; a package test counts eleven exported names |
| `RepoMap` | `(map_tokens=1024, root=None, main_model=None, io=None, repo_content_prefix=None, verbose=False, max_context_window=None, map_mul_no_files=8, refresh="auto", tags_cache=None)` |
| `RepoMap.get_repo_map` | `(chat_files, other_files, mentioned_fnames=None, mentioned_idents=None, force_refresh=False) -> str \| None` |
| `RepoMap.get_tags` | `(fname, rel_fname) -> list[Tag]`, through the cache |
| `RepoMap.get_tags_raw` | `(fname, rel_fname)`: iterable of `Tag`, always parses. `get_tags` calls it once per miss; a test subclass counts the calls |

**C1 · Construction.** `io` (`RepoIO`) and `main_model` (`TokenCounter`) are required: `ValueError` naming both. `root` defaults to the current directory; `tags_cache` to memory. The cache is borrowed: the map never closes it. `verbose` adds progress through `io.tool_output`.

**C2 · Tags.** The language comes from the file name (`grep_ast.filename_to_lang`), the text from `io.read_text`, the captures from the query of the language. A capture named `name.definition.*` gives kind `def`, `name.reference.*` gives `ref`, any other name gives nothing; `line` counts from 0. If there are definitions and no references, every name token of the Pygments lexer for the file is added as a `ref` on line `-1`. Unknown language, no grammar, no query, or empty or unreadable text gives no tags.

**C3 · Tag cache.** Key: the absolute file name. Value: `{"mtime": <float>, "data": [Tag, …]}`. An entry is good while the modification time is the same. A file that does not exist gives `[]` and one warning naming it, also when it goes away while the map is made. On `TagCacheError`, from any cache operation: `recreate()` once and go on with what it returns; if that also fails, warn and go on with a dictionary. The map comes out in every case.

**C4 · No map.** `get_repo_map` returns `None` with a budget of zero or less, without `other_files`, or when nothing results. A `RecursionError` gives one `tool_error` and turns the map off for that object.

**C5 · Ranking.** A graph joins each file that references a name with each file that defines it, and PageRank orders the definitions. These raise the weight of a name or file, other things being equal:
- the name is in `mentioned_idents`;
- the name is long (eight characters or more) and structured (snake, kebab or camel case);
- a chat file references it (the strongest);
- its file is in `mentioned_fnames` (relative paths), or a part of its path, its name or its name without extension is in `mentioned_idents`.

These lower it: the name starts with `_`; more than five files define it. Many references from one file count less than proportionally. Names that nobody references keep a small weight; with no references at all, definitions stand in for them. The weights are the author's; the tests check only the order. Files without tags come after the tagged ones. Definitions in chat files are never listed.

**C6 · Determinism.** Same files, same map, in any process and with any `PYTHONHASHSEED`: iterate over sorted data, never over bare sets.

**C7 · Budget.** The map holds the largest prefix of the ranking that fits `map_tokens`, by `main_model.token_count` (long texts may be estimated from a sample). It may go over by 15 % at most. With no chat files and a `max_context_window`, the budget is the smaller of `map_tokens * map_mul_no_files` and `max_context_window - 4096`, when that is positive. Reference size: 500 files with 101,500 lines, in seconds.

**C8 · Text.** Files in alphabetical order of their path relative to `root` (the full path when there is no relative one). A file with chosen definitions is an empty line, `path:` and its lines as drawn by `grep_ast.TreeContext`, with the definition lines as lines of interest, no line numbers, colour, margin or padding, no child context, no last line and no top-of-file scope. A file without them is an empty line and `path`. Lines are cut at 100 characters. The text ends in a newline. `test_contract_repomap.py` has a complete example. `repo_content_prefix` goes first, with `{other}` replaced by `other ` when there are chat files and by nothing when there are none.

**C9 · Refresh.** `manual`: the last map until `force_refresh`. `always`: a new map each time. `files`: the stored map for the same chat files, other files and budget. `auto`: as `files`, also keyed by both mentions, and only when the last map took more than one second. `force_refresh` always computes.

**C10 · Missing files.** A listed file that is not a regular file is skipped, with one warning naming it for the life of the object.

The map does not need `important.py`: files without symbols already appear after the tagged ones.

**Defects not to carry**
- **C-D1.** The last capture of each kind was counted twice (`run();` gave two equal tags). Each captured name gives one tag.

## D. `application/repomap/important.py`: files that explain a repository

| Name | Signature |
|---|---|
| `is_important` | `(file_path: str) -> bool` |
| `filter_important_files` | `(file_paths: list[str]) -> list[str]`: order and repetitions kept |

**D1.** True for a well-known file **at the root** (the path is normalized; both separators work; case matters) and for `.github/workflows/<any>.yml`. The same name in a subfolder is not important.

**D2.** The author compiles the list from the public documentation of each tool. It covers: version control, project documents (readme, contributing, licence, changelog, security), package manifests and locks, editor, linter and formatter settings, build tools, test runners, CI services (including `.circleci/config.yml` and `.github/dependabot.yml`), containers, cloud and hosting, database, web frameworks, API descriptions, runtime versions, documentation sites. The tests fix a minimum of each main group. The list is not the one of earlier versions: names such as `.env.example`, `.npmrc`, `renovate.json` and `pyrightconfig.json` are not in it. No caller uses it today.

## E. `application/repomap/queries/*.scm`: tag queries

Thirty-one files named `<language>-tags.scm`. They must compile with the pinned `tree-sitter-language-pack==0.13.0`. The author learns the node names from the grammar itself: parse a sample with `grep_ast.tsl.get_parser(language)` and read the tree, or read the grammar's `node-types.json`.

**E1.** Only two capture families count: `name.definition.<kind>` and `name.reference.<kind>`, on the node whose text is the name. `<kind>` is free. `name.unused` marks a name that another pattern takes for a use and is not one: the engine drops that reference. Any other capture is a helper of its query and starts with `_`. No documentation-comment handling is needed.

**E2.** `tests/multiagentg/test_contract_tag_queries.py` has one source per language with its exact definitions and its required references. More references are allowed when they are uses of a name; keywords of the language are not.

| Language | Definitions | References |
|---|---|---|
| arduino | functions | calls |
| bash | functions, variables assigned (local ones too) | commands run |
| c | struct and enum with body, union, typedef, function definitions and prototypes | none (lexer) |
| chatito | intents, slots, aliases | slots and aliases used |
| clojure | the name given to any `def…` form | symbols |
| commonlisp | names of `defun`, `defmacro`, `defmethod`, `defclass` | first symbol of a list, except in parameter lists; the quoted class of `make-instance` |
| cpp | as c, plus classes, methods inside a class and `Class::method` (the last part) | none (lexer) |
| csharp | namespace, class, interface, method | base types, constraints, types in `new` and in variable declarations, methods called through a member |
| d | module, struct, interface, class, enum and its members, manifest constants, union, function, `this` of constructors and destructors | calls (templates too), types of parameters and variables |
| dart | class, mixin, extension, enum, type alias, functions, methods, getters, setters, constructors | calls, members used, classes built |
| elisp | `defun`, `defsubst`, `defmacro` | none (lexer) |
| elixir | `defmodule`, `defprotocol`; functions, guards and macros, with or without parentheses, `when` or `do:` | local and remote calls, pipes into a name, modules |
| elm | module, functions and values, types, variants | functions applied, names exposed or imported, types, variants |
| gleam | functions, types (external too), constructors | modules and import aliases, calls, fields called, pipes, types |
| go | package, function, method, type, struct, interface, top-level `var` and `const` | calls (parenthesized too), selectors called, types |
| java | class, interface, method | methods called, classes built, superclass, interfaces implemented |
| javascript | class; method, except `constructor`; function and generator; a variable, assignment, member or object key that receives a function | calls and methods called, except `require`; classes built |
| lua | functions, table functions and methods (last part), functions assigned to a name, a field or a table key | calls, by last part |
| matlab | class, function, method | calls, commands |
| ocaml | module, module type, function (`let` with parameters, or bound to `fun`/`function`), operator, `external`, class, method | applications, `@@` and `\|>` operands, modules, methods sent, operators |
| ocaml_interface | `val` specifications | none (lexer) |
| pony | class, actor, primitive, struct, type alias, trait, interface; constructors, functions, behaviours | calls, by last part; types provided |
| properties | keys | keys inside `${…}` |
| python | class, function, method; see E-D1 | calls, by last part |
| r | names bound to a function with `<-` or `=` | calls, with or without namespace |
| racket | functions of `define` and `define/contract` with a parameter list | first symbol of a list |
| ruby | module, class (last part of a path), `class <<` target, method, `self.` method, new name of an `alias` | calls, and other identifiers and constants |
| rust | module, struct, enum, union, type alias, trait, function, method with body, macro | calls, methods called, macros used, the trait of an `impl` (its type when there is no trait) |
| solidity | contract, interface, library, struct, enum, event, function | calls, by last part; events emitted; contracts inherited; names imported |
| swift | class, struct, protocol, function, method, property, `init`, `deinit`, first parameter of a `subscript` | none (lexer) |
| udev | `LABEL` values, `ENV{…}` assigned | `GOTO` values, `ENV{…}` matched, `$env{…}` |

**E3.** `queries/README.md` is replaced by one that explains E1 and how to add a language, or removed.

**Defects not to carry**
- **E-D1.** A Python name assigned at module level (`LIMIT = 10`) was meant to be a definition and never was, because the pinned grammar has the assignment directly under the module. It must be a definition. Assignments inside functions and classes are not.

## F. `domain/commands/shell.py` and `views.py`: reading a shell command

Callers: `classify.py`, `analisis.py`, `escrituras.py`, `git_riesgo.py`, `application/command_gate.py`. This decides what the execution gate asks, so a doubt always resolves to "opaque" or "has error". Nothing is executed.

`shell.py`:

| Name | Shape |
|---|---|
| `ParseResult` | frozen dataclass: `tree` (tree-sitter `Tree`), `has_error: bool` |
| `parse` | `(command: str) -> ParseResult` |

**F1.** Parses the UTF-8 bytes with the bash grammar of `tree-sitter-language-pack`, offline, with no parser state shared between calls. Wrong syntax never raises: `has_error` is the root node's flag, and is also true when the text holds a NUL, which the grammar can read as part of a word. A lone surrogate raises `UnicodeEncodeError`.

`views.py`, all frozen dataclasses; `node` and `parse_result` take part neither in equality nor in `repr`:

| Name | Shape |
|---|---|
| `ShellProgram` | `source: str`, `source_bytes: bytes`, `parse_result: ParseResult` |
| `ShellWord` | `text: str`, `node_type: str`, `opaque: bool`, `node: Node` |
| `ShellCommand` | `name: ShellWord \| None`, `words: tuple[ShellWord, …]`, `assignments: tuple[ShellWord, …]`, `node`, `has_error: bool = False` |
| `ShellPipeline` | `commands: tuple[ShellCommand, …]`, `complete: bool`, `node`, `has_error: bool = False` |
| `view_shell_program` | `(source: str, parse_result: ParseResult) -> ShellProgram`; `ValueError` containing `byte length` when the tree does not span the source |
| `parse_shell_program` | `(source: str) -> ShellProgram` |
| `node_text` | `(program, node) -> str`, by byte offsets |
| `iter_commands` | `(program) -> Iterator[ShellCommand]` |
| `iter_pipelines` | `(program) -> Iterator[ShellPipeline]` |
| `command_basename` | `(command) -> str \| None`: last component of a `/` path; `None` without a name or with an opaque one |
| `split_short_flags` | `(text: str) -> frozenset[str]`: `-rf` gives `r` and `f`; `-`, `--x` and `x` give nothing |
| `is_long_flag` | `(text: str, name: str) -> bool`: exactly `--name` |
| `split_key_value_word` | `(word) -> tuple[str, str] \| None`: at the first `=`; `None` if opaque, without `=` or with an empty key |

**F2 · Commands.** One per grammar node `command`, wherever it is nested (lists, subshells, functions, loops, substitutions), in source order. An assignment alone, a redirection alone and `[ … ]` are not commands.

**F3 · Parts.** `assignments` are the assignments before the name; `words` everything after it except redirections of any kind and comments. A word keeps its source text and grammar type (`word`, `number`, `string`, …); the name's type is `command_name`.
- The words written behind a redirection (`rm x >log -rf`, `>f rm x`) belong to the command, as the shell reads them, although the
  grammar puts them under the redirection. The first of them is the name when nothing before it is; its `node` is then the word.
- A number, or `{name}`, that touches a redirection operator is its descriptor and not a word: `0<f rm x` is the command `rm`, and
  `0<f` alone is no command. `{name}` also sets `has_error`, because not every shell reads it so.

**F4 · Opaque** means that the text may not be the value. A word is transparent only if it is a plain `word`, or an assignment whose value is a plain `word` or nothing, and its text is not empty and has no white space, quotes, backslash, or any of `` ` $ * ? [ ] { } ( ) < > | & ; ! ~ ``. Everything else is opaque: numbers too, which the grammar types apart. The name follows the same rule.

**F5 · Doubt.** `has_error` is true on a command or pipeline whose node contains an error node or a token the parser had to invent, and on a command with text around its words that no node holds (`zz - 2>f`: the grammar drops the `-`).

**F6 · Pipelines.** One per grammar node `pipeline`. `commands` are its stages that are a simple command, seen through redirections; `complete` is true only if there is one at least and every stage is one. A subshell, a group or an assignment is not. A pipeline whose first stage hangs from a here-document (`cat <<E | sh`) is not complete, because its node does not hold that stage.

## G. `domain/risk/risk.py` and `policy.py`

Callers: the execution gate, `classify.py`, `modes.py`, and the bodies of codemode, imagegen and websearch.

**G-1 · `SecurityRisk`**, a string enum in this order: `UNKNOWN`, `LOW`, `MEDIUM`, `HIGH`, each with its name as value and as `str()`.
- `description` (property): one English sentence per level, all different; MEDIUM contains `Moderate` and UNKNOWN `could not be determined`.
- `is_riskier(other, reflexive=True) -> bool`: LOW < MEDIUM < HIGH; a level is riskier than itself unless `reflexive=False`.
- `<`, `<=`, `>`, `>=` between levels follow that scale, not the alphabet, so `max` and `sorted` work. With something that is not a level they defer to the text comparison.
- Any order comparison with UNKNOWN on either side raises `ValueError`. Equality and hashing are those of the text.

**G-2 · Policies**, pydantic models, with `should_confirm(risk: SecurityRisk = SecurityRisk.UNKNOWN) -> bool`:
- `ConfirmationPolicyBase`: abstract, cannot be created;
- `AlwaysConfirm` and `NeverConfirm`: no fields, always true and always false;
- `ConfirmRisky`: `threshold: SecurityRisk = HIGH` and `confirm_unknown: bool = True`. UNKNOWN answers `confirm_unknown`; any other level is confirmed from the threshold up. A threshold of UNKNOWN is a validation error that names UNKNOWN.

## H. `domain/failures.py`, `domain/models.py`, `domain/harness.py`

`FailureKind` is used by the router, the ladder and the transports, and its values are stored and sent. The records serve the code store. The ports have one implementor, `SqliteStore` for `CodeStore`; the rest have none and are kept by the P-034 verdict of spec 013.

**H1 · `FailureKind`**, a string enum whose members are the upper case of their values, in this order: `invalid_request`, `context_window_exceeded`, `authentication`, `permission`, `rate_limit`, `quota_exhausted`, `overloaded`, `timeout`, `upstream`, `unavailable`. `rate_limit` is worth a retry shortly after; `quota_exhausted` is not, until the provider renews it.

**H2 · Records.** `test_contract_domain_records.py` holds the complete table of fields and defaults; it is the specification of `CodeSession`, `CodeRun`, `CodeItem`, `CodePrompt` and `CodeModel` (pydantic, sharing the base `Record`, frozen, unknown fields refused) and of `CodeDetail`, `CodeItemPage`, `CodeCatalog`, `CodePage`, `ItemUpdate`, `PromptRequest`, `HarnessEvent`, `NativeTurn` and `NativeThread` (frozen dataclasses with slots, field order kept). Types that the table does not show:

| Fields | Type |
|---|---|
| `mode` | `CodeMode` = `config`, `ask`, `auto_review`, `full_access` |
| `CodeRun.status`, `HarnessEvent.status`, `NativeTurn.status` | `RunStatus` = `preparing`, `running`, `stopping`, `completed`, `interrupted`, `failed` |
| `CodeSession.status` | `ready`, `deleting`, `delete_uncertain` |
| `CodePrompt.status` | `pending`, `answering`, `resolved`, `expired` |
| `HarnessEvent.kind` | `turn_started`, `turn_completed`, `item`, `prompt`, `resolved`, `error`, `notice`, `context_usage`, `closed` |
| `request_id` | `str \| int` (`None` allowed in `HarnessEvent`) |
| `raw`, `form`, `error_details`, `native_permission_defaults`, `permission_defaults` | `JsonObject` of `domain/json_types.py`; `\| None` where the default is `None` |
| `context_used_tokens` / `context_window_tokens` | integer from 0 / greater than 0, or `None` |
| `next_before`, `next_cursor` | `tuple[int, int] \| None`, `tuple[int, str] \| None` |
| `created_at`, `updated_at`, `finished_at` | integer milliseconds since 1970 |
| collections | tuples of the record that their name says; `active_*_ids` and `reasoning_efforts`, of `str` |
| `CodeDetail.run`, `HarnessEvent.item`, `HarnessEvent.prompt` | `CodeRun`, `ItemUpdate`, `PromptRequest`, or `None` |

Also public: `now_ms() -> int`; `new_id() -> str` (32 hexadecimal digits, random; `epoch` has the same form); `ACTIVE_RUN_STATUSES`, a frozen set with the first three run states; and the errors `CodeError(Exception)`, its children `CodeConflictError`, `CodeNotFoundError`, `CodeValidationError` and `CodeUnavailableError`, and `NativeHistoryMissing(CodeNotFoundError)`.

**H3 · Ports**, `typing.Protocol` classes. The same test lists the methods of `HarnessConnection`, `HarnessSelection`, `HarnessFactory`, `CodeStore` and `CodeApplicationPort`, their parameters, which are keyword-only and which are awaited. `EventSink` is `Callable[[HarnessEvent], Awaitable[None]]`: each call is awaited, so events keep their order. Types:
- ids, `cwd`, `text`, `model`, `query`, `generation`, `expected_epoch`: `str`; revisions and `limit`: `int` (`limit` is `int | None` for items); `cursor`: `tuple[int, str] | None`; `before`: `tuple[int, int] | None`; `selection`: `HarnessSelection`; `answer`, `response`, `changes`, `permission_defaults`: `JsonObject`; `include_item_ids`: `Sequence[str]`.
- `HarnessConnection` has attributes `generation: str` and `thread_id: str | None`. `create_thread`, `resume_thread` and `read_thread` return `NativeThread`; `start_turn`, the turn id; `supports`, `bool`; `prepare_answer`, `JsonObject`; the rest, `None`.
- `HarnessSelection`: properties `mode: CodeMode`, `model: str`, `reasoning_effort: str | None`, `configuration_key: str`; `open` returns `HarnessConnection`.
- `HarnessFactory` and `CodeApplicationPort`: `availability` returns `tuple[bool, str | None]` (available, and why not); `catalog`, `CodeCatalog`; `prepare`, `HarnessSelection`; `open_history`, `HarnessConnection`.
- `CodeApplicationPort`: `epoch: str` and `cursor: int` properties; `storage_status` returns `JsonObject`; `create_session` and `update_settings`, `CodeSession`; `list_sessions`, `CodePage` (defaults `None`, 25, `""`); `get_detail`, `CodeDetail` (defaults `None`, `()`); `subscribe`, `tuple[object, JsonObject]`; `send` and `stop`, `CodeRun`; `answer`, `CodePrompt`; `delete_session`, `CodeSession | None`.
- `CodeStore`: the returns of section K.

## I. `infrastructure/api/security.py`: who may talk to the server

Callers: `api/`, `agent_server/` (guard, key gate, pairing, execution gate, environment, TUI client).

| Name | Signature |
|---|---|
| `SecurityError` | `Exception(status_code: int, detail: str)`, both as attributes; `str()` is the detail |
| `como_bytes` | `(texto: str) -> bytes`: UTF-8 that also encodes lone surrogates |
| `host_allowed` | `(host: str \| None, expected_port: int \| None = None) -> bool` |
| `origin_allowed` | `(origin: str \| None) -> bool` |
| `check_host_and_origin` | `(host, origin, expected_port=None) -> str \| None`: `None` when admitted; otherwise the reason, with `Host` or `Origin` in it; the host first |
| `require_loopback_admin` | `(client_host, host_header, origin_header) -> None` |
| `require_bearer_auth` | `(auth_header: str \| None, expected_token: str \| None) -> None` |
| `check_request_security` | `(client_host, host_header, origin_header, auth_header, expected_token) -> None` |

Droppable: `require_loopback_admin_fastapi`, `require_secure_fastapi`, `TAURI_SCHEME`, `TAURI_HOSTS`, `JsonObject`.

**I1 · Loopback** is `localhost`, in any case, or an address in `127.0.0.0/8` or `::1`, with or without brackets. Nothing is resolved; `0.0.0.0` and `::` are not loopback. Neither is the IPv4-mapped `::ffff:127.0.0.1`: a server bound to a dual-stack address would answer 403 to local IPv4 clients, and ours binds to `127.0.0.1` (ADR-0002).

**I2 · Host.** One authority: loopback name, optional port, nothing else (no user, path, query or fragment). A stated port must equal `expected_port` when that is known; an absent one is accepted. Missing or malformed is refused, and so is an empty port (`localhost:`).

**I3 · Origin.** Absent or empty is accepted (a local client without a browser). Otherwise scheme and authority only: `http` or `https` on loopback or on `tauri.localhost`, any port; or `tauri` on loopback. `null` and everything else is refused.

**I4 · Requests.** The client address must be loopback, then the host and the origin admitted, or 403 with `local-only` in the detail. Then the credential, or 401. An address refusal comes before a credential one.

**I5 · Bearer.** Exactly two parts, the scheme in any case. Compared in constant time over `como_bytes`, so no text raises. No configured token refuses everybody. The detail never contains either token.

## J. `infrastructure/runner/`: child processes

`lock.py`, `registry.py` and `spawn.py`; exported by `runner/__init__.py`. No production caller; kept by the P-034 verdict of spec 013.

**J1 · `InterprocessFileLock(path: Path)`**: `acquire(*, wait: bool = False, timeout: float | None = None, poll_interval: float = 0.05) -> bool`, `release() -> None`, and a context manager that waits and returns itself.
- Advisory and exclusive between processes and between objects of one process. The system frees it when the holder dies.
- **On-disk protocol**, shared with other versions: on Windows, a lock on the first byte of the file (`msvcrt`), and an empty file gets one NUL byte; elsewhere, an exclusive `flock` on the file. Existing content is kept, and the file stays after `release`.
- The folder is created on `acquire`, not before. Acquiring what is already held is `True`; releasing what is not held does nothing.
- `wait=False` tries once. `wait=True` retries until it succeeds or `timeout` seconds pass, and then returns `False`. A negative timeout is a `ValueError` naming `timeout`. A failed attempt leaves no open file.

**J2 · Registry**: `register_pid(pid)`, `unregister_pid(pid)`, `kill_pid_tree_best_effort(pid)`, `kill_all_best_effort()`, `ensure_atexit_registered()`.
- In memory and per process: **there is no registry file**. Safe between threads.
- Registering anything arranges, once, that whatever is still registered is killed when the interpreter exits. `kill_all_best_effort` kills and forgets it.
- On Windows the whole tree dies by force (`taskkill`); elsewhere the process gets `SIGTERM`. No function raises for a process that is gone or for pid 0.

**J3 · Spawning.** `SpawnConfig` is a dataclass: `cwd: Path`, `command: list[str]`, `env: dict[str, str] | None = None`, `output_format: str = "stream-json"`. `ManagedProcess` is a dataclass: `pid: int`, `process: asyncio.subprocess.Process`, `session_id: str | None = None`.
- `build_managed_env(base_env: dict[str, str] | None = None) -> dict[str, str]`: a copy of the base (ours by default) with `TERM=dumb`, `PYTHONIOENCODING=utf-8`, and `PYTHONUNBUFFERED`, `DISABLE_TELEMETRY`, `DISABLE_ERROR_REPORTING` and `DISABLE_AUTOUPDATER` set to `1`; without the `ANTHROPIC_*` variables, except `ANTHROPIC_API_KEY`. An empty base is taken as it is and gives only the fixed variables, so `SpawnConfig(env={})` starts without `SYSTEMROOT`, which some Windows programs need.
- `async spawn_process(config, sink: EventSink, generation: str) -> ManagedProcess`: starts the program without a shell and with an empty standard input, registers it and returns at once while its output is read in the background by a task that something keeps alive. A program that cannot start raises, and nothing is registered.
- `async terminate_process(managed, timeout: float = 5.0) -> None`: asks, waits, forces, and unregisters in every case.
- `spawn_sync_for_test(command: list[str], cwd: Path) -> subprocess.Popen`: same environment, both outputs in pipes, registered.

**J4 · Events.** Each non-empty line of standard output (UTF-8, damaged bytes replaced) is one `HarnessEvent` with the given generation, awaited in order. The first `session_id` seen is the `thread_id` of that event and the following ones.
- A JSON object gives kind `item`, `raw` = the object, and an `ItemUpdate` with `turn_id` (default `turn-0`), `item_id` (default: any non-empty text), `kind` = its `type` (default `item`), `title`, `raw`, and `text` = its `text`, or its `content`, or the object as JSON. An empty `text` or `content` (`""`, `null`, `[]`, `{}`) counts as absent.
- Any other line gives kind `notice` with the line as `message`, a line of blanks included.

**Defects not to carry**
- **J-D1.** A line that is JSON but not an object (`5`) killed the reader and lost all later output. It is a `notice`.
- **J-D2.** Standard error was never read, so a child that wrote 3 MB there hung. It must be drained and discarded.
- **J-D3.** A line of 200,000 characters killed the reader. Lines up to 16 MiB must arrive; a longer one is reported as one `notice` and reading goes on.
- **J-D4.** `terminate_process` on a finished process raised `ProcessLookupError`. It must return normally.
- **J-D5.** On Windows, `acquire` raised `PermissionError` when another program held an **empty** lock file. It must return `False`, or wait.

## K. `infrastructure/store/sqlite.py`: the code store

`SqliteStore(path: Path | str = ":memory:")` fulfils `CodeStore` and has the properties `epoch: str` and `cursor: int`. Production starts it on `mag.db` (`presentation/cli.py`), and the mount reads `epoch` and `cursor`. `rankings_sqlite.py` and `salud_sqlite.py` (own code, may be read) open the **same file** and use `model_rankings` and `provider_health`.

**K1 · File format.** Databases of installed versions must open unchanged, and an older version must open ours. WAL journal, foreign keys enforced, tables created when absent, no other table. `test_contract_store.py` holds every table, column, type, nullability, key, uniqueness and cascade. Besides:
- column checks: booleans in 0 and 1; `revision`, `version`, `ordinal` and `sequence` above 0; the states of sessions, runs and prompts are those of H2; `provider_health.state` in `ok`, `cooling`, `exhausted`, `auth_dead`, with `fails` 0 by default; `model_rankings.band` in `S`, `A`, `B`, `C`, `unmeasured`;
- a partial unique index: one run per session in an active state;
- ordinary indexes for sessions by `updated_at` and `id`, both descending, and for items by session, run and sequence. The index names in use are `code_one_active_run`, `code_sessions_recent` and `code_items_run`; keep them, so that existing files do not get duplicates.

**K2 · Values.** One column per record field of the same name. `raw`, `form`, `error_details` and `native_permission_defaults` are JSON text with sorted keys, no spaces and ASCII escapes; `None` is NULL. `title_search` and `cwd_search` are the case-folded title and folder. A numeric `request_id` comes back as text. `metadata` has `epoch` (32 hexadecimal digits, written on the first start and never changed) and `cursor` (a decimal number).

**K3 · Running.** `start` opens and reads `epoch` and `cursor`. Several processes and adapters share the file, so a complete one is
opened by reading only, also while another process writes; the write transaction is taken only when a table, an index or one of
those two rows is missing. Several first starts at once all succeed, waiting for each other up to the busy timeout, and share one
`epoch`. A second `start` of the same store returns when the first one has finished opening, and fails if it fails; `close` may be repeated. SQLite never blocks the event loop, and operations are serialized. Each operation is one transaction: on an exception nothing is written, the exception passes through (`sqlite3.IntegrityError` for a broken constraint) and the store stays usable.

**K4 · Operations**

| Method | Behaviour |
|---|---|
| `create(session)` | inserts it; returns what was stored |
| `get_session(id)` | `CodeNotFoundError` if missing |
| `list_sessions(cursor, limit, query="")` → `CodePage` | newest `updated_at` first, then greater `id`; `next_cursor` is `(updated_at, id)` of the last one when there are more; `query` is looked for inside title or folder, ignoring case |
| `update_settings(session, expected_revision)` | stores only `title`, `auto_title`, `model`, `reasoning_effort`, `mode`, `harness_type`; revision and version of the stored session go up by one; `updated_at` is now; returns the stored session |
| `admit_run(session, run, item, expected_revision)` → `(CodeSession, CodeRun)` | as `update_settings`, plus the run with the next ordinal of the session, starting at 1 whatever it brought, and the item; the cursor goes up by one; `CodeConflictError` if a run is active |
| `save_progress(session, expected_revision, *, run, items, prompts)` | if `session.revision` differs from the expected one, stores only `native_thread_id`, `native_permission_defaults`, `native_may_have_input`, `context_used_tokens`, `revision`, `version`, `updated_at`, `status`, `error`, `epoch`; if equal, the session is not touched. Run, items and prompts are inserted, or updated except for their identity: run `ordinal`, `text`, `model`, `mode`, `created_at`; item `run_id`, `sequence`. The cursor goes up by one |
| `claim_prompt(session_id, prompt_id, response_id, generation)` | a pending prompt of that generation becomes `answering` with that `response_id`; the same `response_id` again returns it unchanged, whatever the generation, because it may come from a new connection; anything else is `CodeConflictError`; a missing prompt, `CodeNotFoundError` |
| `get_run`, `latest_run` | the run, or `None`; the latest is the one with the greatest ordinal |
| `runs(id)`, `prompts(id)` | by ordinal; by id |
| `items(id, before, limit)` | the last `limit` items (all if `None`) before `(run ordinal, sequence)`, oldest first |
| `item_page(id, before, limit)` → `CodeItemPage` | the same items, their runs by ordinal, and `next_before` = `(run ordinal, sequence)` of the oldest item when there are earlier ones |
| `delete(id)` | removes the session and, in cascade, all that is its own; keeps the id in `code_deleted`; may be repeated |
| `is_deleted(id)`, `pending_deletions()` | whether the id is in `code_deleted`; the sessions that still exist and are in it |

A revision that is not the expected one is `CodeConflictError`, and a missing session `CodeNotFoundError`, in the three methods that take a revision.

**Defects not to carry**
- **K-D1.** With a `query`, the `cursor` was ignored, so the second page was the first one again, for ever. Both must work together.
- **K-D2.** `%` and `_` in a `query` were wildcards. They are ordinary characters.

---

## Revision 2

Everything the author needs is in [`tasks-r2.md`](tasks-r2.md): requirements (S, T, D), migration (M) and tasks. This section says what
the revision covers and what it changes in the text above.

**Scope.** `scripts/ci.ps1`, `scripts/ci.sh`, `tests/scripts/conftest.py`, `tests/scripts/test_ci_scripts.py`, `tests/scripts/test_powershell_cache.py`,
`domain/harness.py` and `domain/models.py`.

**R2-1 · Scripts and their tests.** Written anew from observable behaviour. Check ids, order, commands and option names stay; the tests become black box. Eight measured defects are not carried (S-D1 to S-D8).

**R2-2 · Domain.** The interface is designed again from what its users need, so G1 and sections H2 and H3 **no longer apply**. Three modules replace the two, one per boundary: `domain/dialogue.py` (what is stored, and the store ports), `domain/driving.py` (the agent program) and `domain/dialogue_service.py` (the clients). H1 stays.

**R2-3 · Nothing is lost.** Every public name of the two modules has a replacement in table M1. The few changes of behaviour are listed in M3; there are no others.

**R2-4 · The file format stays.** K1 and K2 hold unchanged, without a migration: installed databases open, and an older version opens ours. In K3 and K4 the behaviour holds under the new names, with the changes of M3. A test with raw SQL proves every column in both directions (M5).

**R2-5 · Callers.** The runner's output (J4) goes out as the new `Report`. `SqliteStore`, `start`, `close`, `epoch`, `cursor` and `spawn_process` keep their names.

**R2-6 · Notices.** The change of L1 to `THIRD_PARTY_NOTICES.md` counts on this revision too: until it is merged, the tree is not published without the notices that `8bc415a5` removed.

**Order.** After `fix/041-audit` is merged, because both touch `spawn.py` and `sqlite.py`.

**Validation.** Pending.

## Closing requirement

**L1.** With A to K merged into the branch: no file in `src/multiagentg/` has a third-party header; `THIRD_PARTY_NOTICES.md` loses the mentions of `src/multiagentg/`, the section for its Apache-2.0 files and the one about query definitions; `LICENSES/Apache-2.0.txt` goes if nothing else needs it; the queries folder stops being exempt in `scripts/gate_origenes.py`. The notices of `vendor/` stay.

## Problems this spec closes

None recorded. The defects above were found while measuring, and are closed by their task.

## Out of scope

- `vendor/`, and the sections of the notices that cover it.
- Connecting the repo map, the runner or the harness ports to production, or retiring them. Retiring would be less work than rewriting, but the P-034 verdict of spec 013 keeps them until the owner decides.
- A TypeScript query, or any new language.

## Final validation

Pending.
