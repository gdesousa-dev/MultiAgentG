(module_declaration (module_fqn) @name.definition.module)
(struct_declaration (identifier) @name.definition.struct)
(interface_declaration (identifier) @name.definition.interface)
(class_declaration (identifier) @name.definition.class)
(union_declaration (identifier) @name.definition.union)
(enum_declaration (identifier) @name.definition.enum)
(enum_member . (identifier) @name.definition.member)
(manifest_declarator . (identifier) @name.definition.constant)
(function_declaration (identifier) @name.definition.function)
(constructor (this) @name.definition.constructor)
(destructor (this) @name.definition.destructor)

; Calls: plain, through a member, and of a template.
(call_expression . (identifier) @name.reference.call)
(call_expression (type (identifier) @name.reference.call .))
(call_expression (type (template_instance . (identifier) @name.reference.call) .))

; Types of parameters and variables.
(parameter (type (identifier) @name.reference.type))
(variable_declaration (type (identifier) @name.reference.type))
