; Definitions only: the lexer supplies the uses.
; `function_definition` covers `defun` and `defsubst`.

(function_definition name: (symbol) @name.definition.function)
(macro_definition name: (symbol) @name.definition.macro)
