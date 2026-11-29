# Domain and application

Keep profile validation independent of operating system, transport, database and engine. The worker use case consumes the queue and engine ports. Plan and render are different operations with different success states. Never promote a plan into a completed render.
