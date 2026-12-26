(class_definition name: (identifier) @name.definition.class)
(function_definition name: (identifier) @name.definition.function)

; Names assigned by the module itself, not inside a function or a class.
(module
  (assignment
    left: [
      (identifier) @name.definition.constant
      (pattern_list (identifier) @name.definition.constant)
    ]))
(module
  (assignment
    right: (assignment left: (identifier) @name.definition.constant)))

; Calls, by their last part.
(call
  function: [
    (identifier) @name.reference.call
    (attribute attribute: (identifier) @name.reference.call)
  ])
