(class_declaration name: (identifier) @name.definition.class)
(class name: (identifier) @name.definition.class)

((method_definition name: (property_identifier) @name.definition.method)
  (#not-eq? @name.definition.method "constructor"))

(function_declaration name: (identifier) @name.definition.function)
(function_expression name: (identifier) @name.definition.function)
(generator_function_declaration name: (identifier) @name.definition.function)

; A variable, an assignment, a member or a key that receives a function.
(variable_declarator
  name: (identifier) @name.definition.function
  value: [(arrow_function) (function_expression) (generator_function)])

(assignment_expression
  left: [
    (identifier) @name.definition.function
    (member_expression property: (property_identifier) @name.definition.function)
  ]
  right: [(arrow_function) (function_expression) (generator_function)])

(pair
  key: (property_identifier) @name.definition.function
  value: [(arrow_function) (function_expression) (generator_function)])

(field_definition
  property: (property_identifier) @name.definition.method
  value: [(arrow_function) (function_expression)])

; Calls; `require` loads a module and is not one.
((call_expression function: (identifier) @name.reference.call)
  (#not-eq? @name.reference.call "require"))
(call_expression
  function: (member_expression property: (property_identifier) @name.reference.call))

(new_expression
  constructor: [
    (identifier) @name.reference.class
    (member_expression property: (property_identifier) @name.reference.class)
  ])
