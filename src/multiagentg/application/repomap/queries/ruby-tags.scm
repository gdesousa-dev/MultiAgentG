; A class or module written as a path is known by its last part.
(module
  name: [
    (constant) @name.definition.module
    (scope_resolution name: (constant) @name.definition.module)
  ])
(class
  name: [
    (constant) @name.definition.class
    (scope_resolution name: (constant) @name.definition.class)
  ])
(singleton_class
  value: [
    (constant) @name.definition.class
    (scope_resolution name: (constant) @name.definition.class)
  ])

(method name: (_) @name.definition.method)
(singleton_method name: (_) @name.definition.method)
(alias name: (_) @name.definition.method)

; Calls are identifiers too, so this covers both.
(identifier) @name.reference.name
(constant) @name.reference.constant
