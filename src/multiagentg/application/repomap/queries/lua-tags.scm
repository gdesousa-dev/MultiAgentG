; Lua knows a function by the last part of where it is kept: `build`, `Cart.build`
; and `Cart:build` are all `build`. Each way of writing one has its own pattern.

; function build() … end
(function_declaration
  (identifier) @name.definition.function)

; function Cart.build() … end
(function_declaration
  (dot_index_expression "." (identifier) @name.definition.function))

; function Cart:build() … end
(function_declaration
  (method_index_expression ":" (identifier) @name.definition.method))

; build = function() … end, `local` or not
(assignment_statement
  (variable_list . (identifier) @name.definition.function)
  "="
  (expression_list . (function_definition)))

; Cart.build = function() … end
(assignment_statement
  (variable_list . (dot_index_expression "." (identifier) @name.definition.function))
  "="
  (expression_list . (function_definition)))

; { build = function() … end }
(field
  (identifier) @name.definition.function
  "="
  (function_definition))

; build()
(function_call
  (identifier) @name.reference.call
  arguments: (_))

; Cart.build()
(function_call
  (dot_index_expression "." (identifier) @name.reference.call)
  arguments: (_))

; Cart:build()
(function_call
  (method_index_expression ":" (identifier) @name.reference.call)
  arguments: (_))
