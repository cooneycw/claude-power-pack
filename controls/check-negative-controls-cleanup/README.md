# Harness-owned fixture cleanup

The Python case prints a declared finding, completes real fixture deletion,
then raises ENOTEMPTY during cleanup. The shell case creates a real mktemp
directory, prints the finding and exits before removal. The former harness
accepts both as BAD; the structural check makes the Python case UNSIGNALLED
and the shell case internally UNRUNNABLE, rendered UNRESOLVED by the evaluator. The legitimate BAD
partner removes its temporary fixture and retains BAD / aggregate PASS.

The registered control invokes the actual harness on these committed scenarios.
Its constructed anchor claims PASS without executing them. External pytest
checks prevent a harness mutation that blindly self-reports PASS from certifying
itself. No new verdict or wrapper-language exception is added.
