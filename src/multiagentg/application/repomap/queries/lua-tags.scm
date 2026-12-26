; `a.b` and `a:b` are known by their last part.
(function_declaration
  name: [
    (identifier) @name.definition.function
    (dot_index_expression field: (identifier) @name.definition.function)
    (method_index_expression method: (identifier) @name.definition.method)
  ])

; A function assigned to a name or a field.
(assignment_statement
  (variable_list
    . name: [
      (identifier) @name.definition.function
      (dot_index_expression field: (identifier) @name.definition.function)
    ])
  (expression_list . value: (function_definition)))

; A function under a key of a table.
(field name: (identifier) @name.definition.function value: (function_definition))

(function_call
  name: [
    (identifier) @name.reference.call
    (dot_index_expression field: (identifier) @name.reference.call)
    (method_index_expression method: (identifier) @name.reference.call)
  ])
