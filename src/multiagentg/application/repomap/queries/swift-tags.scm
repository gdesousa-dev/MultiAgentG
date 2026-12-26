; Definitions only: the lexer supplies the uses.

(class_declaration
  declaration_kind: ["class" "struct"]
  name: (type_identifier) @name.definition.class)
(protocol_declaration name: (type_identifier) @name.definition.protocol)

(function_declaration name: (simple_identifier) @name.definition.function)
(protocol_function_declaration name: (simple_identifier) @name.definition.method)

; Properties of the file or of a type; a local variable is not one.
(source_file
  (property_declaration
    name: (pattern bound_identifier: (simple_identifier) @name.definition.property)))
(class_body
  (property_declaration
    name: (pattern bound_identifier: (simple_identifier) @name.definition.property)))

(init_declaration name: "init" @name.definition.method)
(deinit_declaration "deinit" @name.definition.method)

; The first parameter of a subscript, with or without modifiers before it.
(subscript_declaration
  . (parameter name: (simple_identifier) @name.definition.subscript))
(subscript_declaration
  (modifiers)
  . (parameter name: (simple_identifier) @name.definition.subscript))
