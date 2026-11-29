# Process entry points

The CLI may enqueue and inspect jobs without a GPU. Only the worker runs the engine adapter. Wire concrete dependencies here. Keep CLI output machine-readable and give missing jobs a nonzero exit status.
