# AI audit reflections

## Database Designer (DD)

The AI-assisted DDL draft gave me a starting point for implementing the Lab 2 design in MySQL. During the review, I found that the trip fee view dropped seconds before rounding, so a booking of one hour and one second was charged for four blocks instead of five. I corrected the calculation and checked both exact and partial blocks in MySQL. The draft helped me move faster, and testing it against the written billing rule showed me where valid SQL could still produce the wrong result.
