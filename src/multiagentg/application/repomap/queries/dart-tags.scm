(class_definition name: (identifier) @name.definition.class)
(mixin_declaration (identifier) @name.definition.mixin)
(extension_declaration name: (identifier) @name.definition.extension)
(enum_declaration name: (identifier) @name.definition.enum)
(type_alias . (type_identifier) @name.definition.type)

(function_signature name: (identifier) @name.definition.function)
(getter_signature name: (identifier) @name.definition.getter)
(setter_signature name: (identifier) @name.definition.setter)

; Constructors that come with a body; a factory has its class and its own name.
(method_signature
  (constructor_signature (identifier) @name.definition.constructor))
(method_signature
  (factory_constructor_signature (identifier) @name.definition.constructor))

; An identifier followed by arguments is called or built.
((identifier) @name.reference.call . (selector (argument_part)))
(new_expression (type_identifier) @name.reference.class)
(const_object_expression (type_identifier) @name.reference.class)

; Members used.
(unconditional_assignable_selector (identifier) @name.reference.member)
(conditional_assignable_selector (identifier) @name.reference.member)
