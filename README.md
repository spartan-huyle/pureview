# flow-trace

**Which flows does this PR change?** flow-trace answers that for Kotlin backends.

When a PR changes a function deep in the stack, say a repository query, the diff doesn't show
which endpoints and jobs now behave differently. flow-trace walks the call graph upward from
every changed function and posts one PR comment:

- **Endpoints that reach the change**: every HTTP route whose request ends up in changed code.
- **Other entry points**: scheduled jobs, consumers and listeners.
- **Review path**: the changed functions in order (repository → manager → controller). Under each one,
  every flow is a checklist from the changed code up to its entry point, with a link to each function's
  lines. A step already listed in an earlier flow is not repeated, e.g.

> **1. `DefaultInvoiceManager.chargeLateFee`** (changed)
> - [ ] Review the change in `InvoiceManager.kt:18-25`
>
> **`POST /api/bookings/{id}/return`**
> - [ ] `DefaultReturnManager.returnBike` in `ReturnManager.kt:18-23`
> - [ ] `BookingController.returnBike` in `BookingController.kt:26`
- **Whole picture** (collapsed): for each entry point, its call tree downward in code order. Functions
  that lead to the change are expanded; the calls next to them are shown but not expanded. This is for
  asking "does this change belong in this layer?", e.g.

```text
▶ BookingController.returnBike
└─ ▶ DefaultReturnManager.returnBike
   ├─ ★ DefaultBookingRepository.byId  (changed)
   ├─ ★ DefaultInvoiceManager.chargeLateFee  (changed)
   │  ├─ · DefaultInvoiceRepository.insert
   │  └─ · DefaultInvoiceManager.lateFeeCents
   └─ · DefaultBookingRepository.markReturned
```

★ changed, ▶ leads to a change, · other call (not expanded).

The comment is edited in place on every push, so a PR has only one of them.

## Try it

No dependencies, just Python 3.9+.

```bash
python3 flow_trace.py . --target InvoiceManager.chargeLateFee     # one function
python3 flow_trace.py . --diff origin/main                         # everything changed on this branch
python3 flow_trace.py . --diff origin/main --format markdown       # the PR comment
gh pr diff 12 | python3 flow_trace.py . --patch -                  # a PR's diff from stdin
```

`demo/` holds a small bike-rental booking service to try it on.

## Use it on your repo

Copy `flow_trace.py` and `.github/workflows/flow-trace.yml` into the repo. The workflow needs
`pull-requests: write` and uses the built-in `GITHUB_TOKEN`.

## How it works

1. Index every `src/main/**/*.kt`: classes, their supertypes, constructor-injected fields
   (`private val repo: BookingRepository`), and functions with their line ranges.
2. Resolve calls like `repo.byId(...)` through the field's declared type to every implementation
   of that interface.
3. Mark entry points: functions under `@Controller` with `@Get`/`@Post`/`@Put`/`@Patch`/`@Delete`,
   and functions nobody calls.
4. Map the diff's changed lines to functions, then walk callers breadth-first, keeping the shortest
   chain per entry point.
5. For the whole picture, walk the same graph downward from each entry point, ordering calls by
   where they appear in the function body.

## Limits

It reads source text; it does not run the Kotlin compiler. So it can miss or invent calls through:

- interceptors and other annotation-driven (AOP) code,
- handlers called from a list or map, lambdas passed around, local variables,
- two classes with the same simple name in different packages (they are merged).

Treat the comment as a map for the reviewer, not proof.
