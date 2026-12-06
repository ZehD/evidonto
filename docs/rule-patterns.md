# Rule patterns

A rule proposal is **atomic**: it can fail in exactly one way. "A reservation can be cancelled
only if it is active and belongs to the caller" is two rules. Keeping rules atomic is what makes
each one testable on its own and traceable to one sentence of a source.

Every rule has:

| Field | Example |
|---|---|
| `rule_kind` | `value_in` |
| `target` | `Cancellation` (the class whose instances the rule constrains) |
| `path` | `["target reservation", "status"]` (property labels from the target to the constrained value) |
| `params` | `{"values": ["Active"]}` |
| `statement` | the sentence of the policy, as close to the source as possible |
| `message` | what an agent or a user is told when the rule is violated |

## Supported patterns

These kinds compile to SHACL. Each compiled rule becomes one `sh:NodeShape` with
`sh:targetClass` set to the target and one property shape whose `sh:path` is the rule's path (a
SHACL sequence path when it has more than one step).

| Kind | Question | SHACL | Parameters |
|---|---|---|---|
| `existence` | Is there a value at all? | `sh:minCount 1` (+ `sh:class` of the range for object properties) | none |
| `cardinality` | How many values? | `sh:minCount` / `sh:maxCount` | `min`, `max` (at least one) |
| `value_in` | Is the value one of the allowed ones? | `sh:in ( ... )` of individuals | `values` (list or comma-separated); `excluded` is kept for review only |
| `datatype` | Is the literal of the right type? | `sh:datatype` | `datatype` (defaults to the property's range) |

Example: "A reservation can only be cancelled when its status is active."

```turtle
shape:rule-cancellation-requires-reservation-st-a9caa2 a sh:NodeShape ;
    rdfs:label "Cancellation requires reservation status Active"@en ;
    evo:ruleId "rule-cancellation-requires-reservation-st-a9caa2" ;
    sh:targetClass air:Cancellation ;
    sh:property [
        sh:path ( air:targetReservation air:status ) ;
        sh:in ( air:Active ) ;
        sh:severity sh:Violation ;
        sh:message "A reservation can only be cancelled when its status is active."@en
    ] .
```

Note that `sh:in` only constrains values that exist: a cancellation whose reservation has no
status at all conforms to this shape. Pair it with an `existence` rule when the value is
mandatory.

## Not compiled yet

These kinds are proposed, reviewed and listed in the traceability matrix, but `evidonto build`
skips them and the quality report lists them under "Rules not compiled":

| Kind | Example | Planned SHACL |
|---|---|---|
| `relational` | the reservation must belong to the customer who asks to cancel it | `sh:equals` / `sh:disjoint` between two paths |
| `comparison` | a checked bag must not weigh more than 23 kg; cancellation within 24 hours of booking | `sh:maxInclusive` and friends for constants; SHACL-SPARQL for comparisons between values |
| `business` | anything else, including rules the heuristic backend could not classify | SHACL-SPARQL, written or confirmed by a person |

## Rule tests

For every compiled rule, `evidonto validate` generates two graphs: one that satisfies the rule
and one that violates it, and validates each against **that rule's shape alone**, so a failing
test always points at one rule.

| Kind | Passing graph | Violating graph |
|---|---|---|
| `existence` | focus node with one value | focus node without the property |
| `cardinality` | `min` values (or `max` when there is no minimum) | `max + 1` values (or `min - 1`) |
| `value_in` | the first allowed individual | a node outside the list |
| `datatype` | a literal of the datatype | a literal of another datatype |

The fixture generator handles single-step paths. Rules with a sequence path are compiled and
used by `validate --data`, but their tests are reported as skipped for now.

## Writing good rules by hand

- Name the rule after what it checks, not after the source: `Reservation with at most 5 passengers`.
- Keep the statement close to the source text, and put the explanation for the agent in `message`.
- Prefer a path through the request to a rule on the stored entity when the rule is about an
  action: a cancellation targets a reservation (`target reservation / status`), the reservation
  itself is not "cancellable".
- Edit parameters from the command line:

  ```bash
  evidonto review edit rule-passenger-with-at-most-4 params.max=3 --note "policy update 2026-11"
  evidonto review edit rule-cancellation-requires path="target reservation/status"
  ```
