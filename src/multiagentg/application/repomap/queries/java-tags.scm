(class_declaration name: (identifier) @name.definition.class)
(interface_declaration name: (identifier) @name.definition.interface)
(method_declaration name: (identifier) @name.definition.method)

(method_invocation name: (identifier) @name.reference.call)
(object_creation_expression type: (type_identifier) @name.reference.class)
(object_creation_expression
  type: (generic_type (type_identifier) @name.reference.class))

; What a type extends or implements.
(superclass (type_identifier) @name.reference.class)
(super_interfaces (type_list (type_identifier) @name.reference.interface))
(extends_interfaces (type_list (type_identifier) @name.reference.interface))
