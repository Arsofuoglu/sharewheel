# AI audit reflections

## Database Designer (DD)

The AI-assisted DDL draft gave me a starting point for implementing the Lab 2 design in MySQL. During the review, I found that the trip fee view dropped seconds before rounding, so a booking of one hour and one second was charged for four blocks instead of five. I corrected the calculation and checked both exact and partial blocks in MySQL. The draft helped me move faster, and testing it against the written billing rule showed me where valid SQL could still produce the wrong result.

## Client & Endpoint Developer (CED)

I built the screens, so I read the audit by asking what each weakness would mean for a person using the app. For me the most serious one is W2, double payment. A member who is charged twice for one trip loses money and stops trusting the service. Our app already refuses a second payment, but the audit is right that MySQL alone accepted one when we tried it. We tested two unique indexes that close this gap, and the app shows their 1062 error as "This trip is already paid". I disagree with the "Low" rating of W7, zone capacity. It is a small gap for a database, but a member who drives to a full car park has a real problem. I added a warning to the app that names the nearest zone with a free space. I chose a warning and not a block, because a member who cannot end the trip would collect late penalties. The audit covers the DDL, so it could not find problems on the screens. We saw overlapping map labels and cut-off buttons only when we opened the app with the seed data.
