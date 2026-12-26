(module_declaration name: (upper_case_qid) @name.definition.module)

; Only what the file declares at its top level.
(file
  (value_declaration
    functionDeclarationLeft: (function_declaration_left
      . (lower_case_identifier) @name.definition.function)))

(type_declaration name: (upper_case_identifier) @name.definition.type)
(type_alias_declaration name: (upper_case_identifier) @name.definition.type)
(union_variant name: (upper_case_identifier) @name.definition.variant)

; Functions applied.
(function_call_expr
  target: (value_expr
    name: (value_qid (lower_case_identifier) @name.reference.call)))

; Names exposed or imported.
(exposed_value (lower_case_identifier) @name.reference.name)
(exposed_type (upper_case_identifier) @name.reference.type)

; Types and variants.
(type_ref (upper_case_qid (upper_case_identifier) @name.reference.type))
(value_expr name: (upper_case_qid (upper_case_identifier) @name.reference.variant))
(union_pattern (upper_case_qid (upper_case_identifier) @name.reference.variant))
