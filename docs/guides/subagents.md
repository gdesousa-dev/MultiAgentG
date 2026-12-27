# Subagents in the background

The `subagent` tool starts another agent on a task and lets the conversation go on meanwhile. A
conversation has it when its tools name `subagent`. What may be called, and what a child may do, is
in [agents](agents.md): the same declarations, the same rules, the same gate.

## The call

| Field | | What it is |
|---|---|---|
| `agent` | required | an agent whose `mode` is `subagent` or `all`, by its exact name |
| `description` | required | a short label; it names a new child and does nothing when one is continued |
| `prompt` | required | what the child has to do. It sees nothing else of the conversation |
| `sessionID` | optional | the child to continue. Left out, a new one is created |
| `background` | optional, `true` | `false` waits for the result |

The answer always has the same five keys: `sessionID`, `agent`, `state`, `result` and `error`.

| `state` | When | `result` | `error` |
|---|---|---|---|
| `running` | a background call, at once | empty | empty |
| `completed` | the child finished | its final response, whole | empty |
| `error` | it failed or was stopped, or the call started nothing | empty | the reason |

## When a background child ends

The conversation gets one message with source `environment` and those five keys as JSON. Two things
differ from the answer of a call that waited: what the product knows to be a secret is redacted, and
a result or an error longer than 4000 characters is cut and ends in `…`. There is one message for
each time the child works in the background, and none for a call that waited.

The message does not start a turn of the parent: it is read in the next one.

## Continuing a child

Pass its `sessionID` and the same `agent`. The child keeps its history and runs with the declaration
of its agent in force now.

| The child is | `background = true` | `background = false` |
|---|---|---|
| idle | works again, and a message tells the end | works again, and the call waits |
| working | the prompt joins what it is doing | the prompt joins, and the call waits for the same end |

While a call of yours waits for its result, for a confirmation above all, the message of a child
that ends waits too, and follows the result.

A prompt that joins starts no second child and no second message. A `sessionID` of another
conversation, another agent's name or an id in any other form is refused before anything starts.
A child is continued while its conversation is open in the server; after a restart it is not.

## Limits

- **Permissions.** The gate decides the call as `subagent <agent>` before the child exists, so
  `subagent * deny` takes the tool away and `subagent explore allow` lets it start without asking. A
  parent whose execution is `plan` starts none. The child is decided with its own definition, and
  what would ask for a confirmation is asked to you (see below).
- **Never more than its parent.** What the agent that launched a child is denied or has to confirm,
  the child is too: its rules, execution, permission mode, confirmation policy and step cap apply on
  top of the child's own, and the strictest wins. A child also gets no tool that its parent's
  declared `tools` leave out or that its parent's conversation was opened without; `grep`, `glob`,
  `webfetch` and `websearch` only need the parent to have one that does the same. With the permission mode `preguntar`, the default, the
  `allow` rules of `explore` lift nothing its parent asks.
- **You are asked, not the parent.** What a child has to confirm appears in the tray of
  confirmations (the canvas shows it over any screen, the terminal in its tray) with the name of the
  subagent and what it wants to run. Your answer covers that action alone; stopping the parent
  withdraws the question, five minutes without an answer refuse it, and a prompt sent to a child
  that waits is refused. Where nobody can answer (`mag run`, an editor, an automation) it is refused
  at once.
- **Steps and money.** A child has the parent's limit of iterations and its own `steps`. The only
  money limits of a conversation of the server or of `mag run` are the monthly ones
  ([monthly budget](monthly-budget.md)): neither sets a limit of its own for a conversation, so
  there is no share of one for a child.
- **Depth.** A subagent starts no other. The tools `subagent`, `task` and `delegate` are left out of
  a child, whether its declaration names them or another tool brings them, and a call from a child is
  refused.
- **Stopping.** Pausing or interrupting the conversation stops its children, of both tools, those in
  the background too: they start no other action. After an interrupt each child of `subagent` also
  ends with a message, since the answer of a call that was waiting for it is lost.
  A call that waits for a child still in its model call stops waiting after 5 seconds, so that
  stopping and deleting the conversation do not hang on it; a message tells when the child ends.
- **Idle.** The server does not close as idle a conversation with a subagent at work.
- **Closing.** When the conversation closes, its children are stopped and waited for, 10 seconds in
  all. One that is waiting for its model may take longer: it stops when that answer arrives, and
  closes itself then.
