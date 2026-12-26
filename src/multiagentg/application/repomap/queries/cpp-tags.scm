; Definitions only: the lexer supplies the uses.

[
  (class_specifier name: (type_identifier) @name.definition.class body: (_))
  (struct_specifier name: (type_identifier) @name.definition.struct body: (_))
  (union_specifier name: (type_identifier) @name.definition.union body: (_))
  (enum_specifier name: (type_identifier) @name.definition.enum body: (_))
]

(type_definition
  declarator: [
    (type_identifier) @name.definition.type
    (pointer_declarator declarator: (type_identifier) @name.definition.type)
  ])

; Free functions, constructors and the methods written inside a class.
(function_declarator
  declarator: [
    (identifier) @name.definition.function
    (field_identifier) @name.definition.method
  ])

; `Class::method`, however deep the scope goes: the last part is the name.
(function_declarator
  declarator: (qualified_identifier
    name: [
      (identifier) @name.definition.method
      (qualified_identifier name: (identifier) @name.definition.method)
    ]))
