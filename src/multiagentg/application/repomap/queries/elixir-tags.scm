; The language writes its own definitions as calls.

(call
  target: (identifier) @_keyword
  (arguments (alias) @name.definition.module)
  (#any-of? @_keyword "defmodule" "defprotocol"))

; A head with parentheses, without them, or followed by `when`.
(call
  target: (identifier) @_keyword
  (arguments
    . [
      (identifier) @name.definition.function
      (call target: (identifier) @name.definition.function)
      (binary_operator
        left: [
          (identifier) @name.definition.function
          (call target: (identifier) @name.definition.function)
        ]
        operator: "when")
    ])
  (#any-of? @_keyword
    "def" "defp" "defmacro" "defmacrop" "defguard" "defguardp" "defdelegate"))

((call target: (identifier) @name.reference.call)
  (#not-any-of? @name.reference.call
    "def" "defp" "defmacro" "defmacrop" "defguard" "defguardp" "defdelegate"
    "defmodule" "defprotocol" "defimpl" "defstruct" "defexception" "if" "unless"
    "case" "cond" "with" "for" "quote" "unquote" "import" "alias" "require" "use"
    "receive" "try" "raise"))

(call target: (dot right: (identifier) @name.reference.call))
(binary_operator operator: "|>" right: (identifier) @name.reference.call)
(alias) @name.reference.module

; `@doc "…"` reads as a call of `doc`, and only names an attribute.
(unary_operator "@" (call . (identifier) @name.unused))
