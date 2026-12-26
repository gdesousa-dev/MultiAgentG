; `(define (name ...) ...)` defines a function; `(define name ...)` does not.
(list
  . (symbol) @_keyword
  . (list . (symbol) @name.definition.function)
  (#any-of? @_keyword "define" "define/contract"))

((list . (symbol) @name.reference.call)
  (#not-any-of? @name.reference.call
    "define" "define/contract" "lambda" "let" "let*" "letrec" "if" "cond" "when"
    "unless" "case" "begin" "quote" "set!" "require" "provide" "->"))
