; `defun`, `defmacro` and `defmethod` share one node.
(defun_header function_name: (sym_lit) @name.definition.function)

(list_lit
  . value: (sym_lit) @_head
  . value: (sym_lit) @name.definition.class
  (#eq? @_head "defclass"))

; The first symbol of a list is what it calls.
((list_lit . value: (sym_lit) @name.reference.call)
  (#not-any-of? @name.reference.call
    "defclass" "let" "let*" "if" "when" "unless" "cond" "case" "progn" "lambda"
    "quote" "setq" "setf" "loop" "flet" "labels"))

; A parameter list calls nothing.
(defun_header lambda_list: (list_lit . value: (sym_lit) @name.unused))
(defun_header
  lambda_list: (list_lit value: (list_lit . value: (sym_lit) @name.unused)))

(list_lit
  . value: (sym_lit) @_head
  . value: (quoting_lit value: (sym_lit) @name.reference.class)
  (#eq? @_head "make-instance"))
