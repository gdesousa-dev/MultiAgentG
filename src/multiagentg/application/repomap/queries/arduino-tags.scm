; Functions of a sketch, and the calls made by name or through a member.

(function_definition
  declarator: (function_declarator
    declarator: (identifier) @name.definition.function))

(call_expression
  function: [
    (identifier) @name.reference.call
    (field_expression field: (field_identifier) @name.reference.call)
  ])
