(function name: (identifier) @name.definition.function)
(external_function name: (identifier) @name.definition.function)
(type_definition (type_name name: (type_identifier) @name.definition.type))
(type_alias (type_name name: (type_identifier) @name.definition.type))
(external_type (type_name name: (type_identifier) @name.definition.type))
(data_constructor name: (constructor_name) @name.definition.constructor)

; Modules and the names they are imported as.
(import module: (module) @name.reference.module)
(import alias: (identifier) @name.reference.module)

; Calls, fields called and pipes.
(function_call function: (identifier) @name.reference.call)
(function_call function: (field_access field: (label) @name.reference.call))
(binary_expression operator: "|>" right: (identifier) @name.reference.call)

(type name: (type_identifier) @name.reference.type)
