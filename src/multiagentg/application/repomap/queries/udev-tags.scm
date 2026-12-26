(assignment key: "LABEL" (value (content) @name.definition.label))
(assignment key: "ENV" (env_var) @name.definition.env)

(assignment key: "GOTO" (value (content) @name.reference.label))
(match key: "ENV" (env_var) @name.reference.env)
(var_sub "$env" (env_var) @name.reference.env)
