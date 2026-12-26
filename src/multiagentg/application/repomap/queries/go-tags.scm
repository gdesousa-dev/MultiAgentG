(package_clause (package_identifier) @name.definition.package)
(function_declaration name: (identifier) @name.definition.function)
(method_declaration name: (field_identifier) @name.definition.method)
(type_spec name: (type_identifier) @name.definition.type)
(type_alias name: (type_identifier) @name.definition.type)

; Constants and variables of the package, not those of a function.
(source_file (const_declaration (const_spec name: (identifier) @name.definition.constant)))
(source_file (var_declaration (var_spec name: (identifier) @name.definition.variable)))
(source_file
  (var_declaration
    (var_spec_list (var_spec name: (identifier) @name.definition.variable))))

; Calls, also through parentheses, and selectors called.
(call_expression
  function: [
    (identifier) @name.reference.call
    (parenthesized_expression (identifier) @name.reference.call)
    (selector_expression field: (field_identifier) @name.reference.call)
  ])

(type_identifier) @name.reference.type
