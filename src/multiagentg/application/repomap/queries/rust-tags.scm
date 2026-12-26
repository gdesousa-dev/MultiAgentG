(mod_item name: (identifier) @name.definition.module)
(struct_item name: (type_identifier) @name.definition.struct)
(enum_item name: (type_identifier) @name.definition.enum)
(union_item name: (type_identifier) @name.definition.union)
(type_item name: (type_identifier) @name.definition.type)
(trait_item name: (type_identifier) @name.definition.trait)
; A method without a body is a `function_signature_item` and is left out.
(function_item name: (identifier) @name.definition.function)
(macro_definition name: (identifier) @name.definition.macro)

(call_expression
  function: [
    (identifier) @name.reference.call
    (field_expression field: (field_identifier) @name.reference.call)
    (scoped_identifier name: (identifier) @name.reference.call)
    (generic_function
      function: [
        (identifier) @name.reference.call
        (field_expression field: (field_identifier) @name.reference.call)
        (scoped_identifier name: (identifier) @name.reference.call)
      ])
  ])

(macro_invocation
  macro: [
    (identifier) @name.reference.macro
    (scoped_identifier name: (identifier) @name.reference.macro)
  ])

; The trait an `impl` provides, or else the type it extends.
(impl_item
  trait: [
    (type_identifier) @name.reference.trait
    (generic_type type: (type_identifier) @name.reference.trait)
    (scoped_type_identifier name: (type_identifier) @name.reference.trait)
  ])
(impl_item
  !trait
  type: [
    (type_identifier) @name.reference.type
    (generic_type type: (type_identifier) @name.reference.type)
  ])
