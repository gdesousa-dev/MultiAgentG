; Whatever a `def...` form names is a definition.
(list_lit
  . value: (sym_lit name: (sym_name) @_head)
  . value: (sym_lit name: (sym_name) @name.definition.var)
  (#match? @_head "^def"))

; Every other symbol is a use, except the special forms.
((sym_lit name: (sym_name) @name.reference.symbol)
  (#not-match? @name.reference.symbol
    "^(def.*|fn|let|if|do|when|cond|loop|recur|quote|var|ns|new|throw|try|catch|finally)$"))
