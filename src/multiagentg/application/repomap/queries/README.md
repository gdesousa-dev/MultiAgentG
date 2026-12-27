# Tag queries

One tree-sitter query per language, named `<language>-tags.scm`, where the
language is what `grep_ast.filename_to_lang` answers for a file name. The repo
map reads these captures, each put on the node whose text is the name:

- `name.definition.<kind>`: the file declares the name.
- `name.reference.<kind>`: the file uses the name.
- `name.unused`: the node looks like a use and is not one, whatever another
  pattern says.

`<kind>` is free and only documents the pattern. Any other capture name is a
helper, usually for a predicate. A node captured as a definition is never a use
as well, so a broad reference pattern is safe. When a query finds definitions
and no uses, the map takes the uses from the lexer of the file, so a language may
ship definitions only.

## Adding a language

1. Parse a sample with `grep_ast.tsl.get_parser(language)` and read the tree for
   the node and field names.
2. Write `<language>-tags.scm` with the captures above.
3. Add the case to `tests/multiagentg/test_contract_tag_queries.py`: the source,
   its exact definitions and the references it must yield.
