(binary_operator
  lhs: (identifier) @name.definition.function
  operator: ["<-" "="]
  rhs: (function_definition))

; With or without a namespace.
(call
  function: [
    (identifier) @name.reference.call
    (namespace_operator rhs: (identifier) @name.reference.call)
  ])
