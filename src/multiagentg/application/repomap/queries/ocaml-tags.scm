(module_binding (module_name) @name.definition.module)
(module_type_definition (module_type_name) @name.definition.interface)

; A `let` is a function when it takes parameters or is bound to one.
(let_binding
  pattern: (value_name) @name.definition.function
  (parameter))
(let_binding
  pattern: (value_name) @name.definition.function
  body: [(fun_expression) (function_expression)])

(let_binding pattern: (parenthesized_operator (_) @name.definition.operator))
(external (value_name) @name.definition.function)
(class_binding (class_name) @name.definition.class)
(method_definition (method_name) @name.definition.method)

(application_expression
  function: (value_path (value_name) @name.reference.call))

; Operators, and what `@@` and `|>` join.
(infix_expression operator: (_) @name.reference.operator)
(infix_expression
  left: (value_path (value_name) @name.reference.call)
  operator: [(concat_operator) (rel_operator)] @_operator
  (#any-of? @_operator "@@" "|>"))
(infix_expression
  operator: [(concat_operator) (rel_operator)] @_operator
  right: (value_path (value_name) @name.reference.call)
  (#any-of? @_operator "@@" "|>"))

(module_path (module_name) @name.reference.module)
(method_invocation method: (method_name) @name.reference.method)
