(contract_declaration name: (identifier) @name.definition.contract)
(interface_declaration name: (identifier) @name.definition.interface)
(library_declaration name: (identifier) @name.definition.library)
(struct_declaration name: (identifier) @name.definition.struct)
(enum_declaration name: (identifier) @name.definition.enum)
(event_definition name: (identifier) @name.definition.event)
(function_definition name: (identifier) @name.definition.function)

; Calls, by their last part.
(call_expression
  function: (expression
    [
      (identifier) @name.reference.call
      (member_expression property: (identifier) @name.reference.call)
    ]))

(emit_statement
  name: (expression
    [
      (identifier) @name.reference.event
      (member_expression property: (identifier) @name.reference.event)
    ]))

(inheritance_specifier
  ancestor: (user_defined_type (identifier) @name.reference.contract .))

(import_directive import_name: (identifier) @name.reference.name)
