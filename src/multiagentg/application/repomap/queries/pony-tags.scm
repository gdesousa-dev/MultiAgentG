(class_definition (identifier) @name.definition.class)
(actor_definition (identifier) @name.definition.actor)
(primitive_definition (identifier) @name.definition.primitive)
(struct_definition (identifier) @name.definition.struct)
(type_alias (identifier) @name.definition.type)
(trait_definition (identifier) @name.definition.trait)
(interface_definition (identifier) @name.definition.interface)

(constructor (identifier) @name.definition.constructor)
(method (identifier) @name.definition.function)
(behavior (identifier) @name.definition.behavior)

; Calls, by their last part.
(call_expression
  callee: [
    (identifier) @name.reference.call
    (member_expression (identifier) @name.reference.call .)
  ])

; Types provided.
(base_type name: (identifier) @name.reference.type)
