; Definitions only: the lexer supplies the uses.

[
  (struct_specifier name: (type_identifier) @name.definition.struct body: (_))
  (union_specifier name: (type_identifier) @name.definition.union body: (_))
  (enum_specifier name: (type_identifier) @name.definition.enum body: (_))
]

(type_definition
  declarator: [
    (type_identifier) @name.definition.type
    (pointer_declarator declarator: (type_identifier) @name.definition.type)
    (function_declarator
      declarator: (parenthesized_declarator
        (pointer_declarator declarator: (type_identifier) @name.definition.type)))
  ])

; Definitions and prototypes alike.
(function_declarator declarator: (identifier) @name.definition.function)
