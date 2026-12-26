(namespace_declaration name: (_) @name.definition.namespace)
(file_scoped_namespace_declaration name: (_) @name.definition.namespace)
(class_declaration name: (identifier) @name.definition.class)
(interface_declaration name: (identifier) @name.definition.interface)
(method_declaration name: (identifier) @name.definition.method)

; Base types.
(base_list
  [
    (identifier) @name.reference.type
    (generic_name (identifier) @name.reference.type)
    (qualified_name name: (identifier) @name.reference.type)
    (qualified_name name: (generic_name (identifier) @name.reference.type))
  ])

; Constraints, `new` and variable declarations.
(type_parameter_constraint
  type: [
    (identifier) @name.reference.type
    (generic_name (identifier) @name.reference.type)
  ])

(object_creation_expression
  type: [
    (identifier) @name.reference.class
    (generic_name (identifier) @name.reference.class)
    (qualified_name name: (identifier) @name.reference.class)
  ])

(variable_declaration
  type: [
    (identifier) @name.reference.type
    (generic_name (identifier) @name.reference.type)
    (qualified_name name: (identifier) @name.reference.type)
  ])

; Methods called through a member.
(invocation_expression
  function: (member_access_expression
    name: [
      (identifier) @name.reference.call
      (generic_name (identifier) @name.reference.call)
    ]))
