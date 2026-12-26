# Transport stream verdicts

This page states how Networka judges a transport stream of a lab test: how an outage gets its bounds, and which evidence gives ERROR instead of PASS or FAIL. [Continuous TCP and UDP](../lab-tests.md#continuous-tcp-and-udp) shows how to add a transport stream and read its report. [ADR 0033](../adr/0033-a-transport-stream-is-judged-by-its-outage-against-a-limit-in-the-step-as-a-ping-stream-is.md) records why a transport stream is judged by its outage.

## Outage bounds

An outage is a run of consecutive records or datagrams that were not delivered in time. It has a lower and an upper bound, counts with its whole length in every step it overlaps and is judged against the limit [as a ping outage is](../lab-tests.md#verdict). The quiet window and the closing window allow none.

### TCP

TCP uses one connected socket for both directions, from before the quiet window to the end of measurement. The receiving application verifies the identity, order and payload of each record. A reset or early close of the original socket fails the step in which it happens. TCP loses no record. It delivers the record late, and a record read after its arrival deadline is a late record. The lower bound of a TCP outage runs from the stamp of its first late record to the read of its last one. The upper bound starts at the stamp of the last record delivered in time before it. A sender cannot write its next record while the socket has no room, so a long outage holds fewer late records than its length suggests. Records still unread when the workers stop leave the outage without an upper bound: it fails once its lower bound reaches the limit and gives ERROR below it. A record that is unread when the workers stop and still within its arrival deadline is not judged.

### UDP

UDP sends numbered datagrams in both directions without a connection handshake. A datagram that misses its arrival deadline counts as lost. A datagram that the sending host refuses, because its interface is down or it has no route, counts as lost too, and the report gives the number and the reason. The lower bound of a UDP outage runs from the first to the last lost send. The upper bound runs between the delivered sends before and after it. A duplicated datagram fails the step unless `max_duplicates` allows it.

### In one step

The lower bound of an outage in a step is its longest stretch of late records or lost datagrams that overlaps the step. An unobserved record or datagram ends a stretch, and so does a pause.

A step that only a pause or unobserved records of an outage overlap gets the upper bound of that outage and no lower bound. So does a step that its late records reach only because a worker read them late: a record read up to one arrival deadline after a worker woke may have arrived when that worker stopped looking.

## Pauses and late workers

Evidence that cannot decide gives ERROR. A sender that paused and a worker that ran late both leave time in which nothing was observed.

### A sender paused

A sender that paused may hide an outage. A pause with nothing late or lost beside it is an outage with an upper bound alone. It passes a limit that it fits within and gives ERROR under a smaller one, including 0. A pause beside late records or lost datagrams raises the upper bound of their outage. A pause that lasts until the workers stop leaves no upper bound.

A UDP pause is a stretch without a send that is longer than the arrival deadline less half an interval, and more than 50 ms longer than one interval. The arrival deadline counts up to 500 ms here, the reply deadline of a ping, because a datagram sent in the pause could have been lost whatever its deadline is.

TCP delivers in order, so a record sent on schedule would have been read no later than the next record. A TCP pause is a send that came more than 50 ms behind its slot and whose record is read too late for that slot. Its upper bound runs to that read. A TCP sender that waits for room in the socket has not paused: that time is part of the outage, and behind a late record the pause counts from the read of that record.

### A worker ran late

A worker ran late when it woke more than 50 ms later than it asked to, because the lab machine kept it from running. It records each such stretch. Nothing was observed in that stretch, so it does not count against the path, and neither does up to one more arrival deadline after it, in which the records that queued up behind the worker arrive. The stretch comes off the lower bound of a TCP outage. A record or datagram that is late, lost or unread only with that time counts as neither delivered nor late or lost. The report gives the number as `unobserved` and names the cause, `a worker ran late`. A run of them alone is an outage with an upper bound alone.

A worker held for less than about 100 ms may leave no record of it, and a record it read in that time looks that much later. A record delivered within about 100 ms of its arrival deadline can therefore count as late, and an `arrival_ms` below about 100 ms measures the lab machine as much as the path.

## Quiet and closing window

A late record or a lost datagram in the quiet window gives ERROR, because the lab was not clean before the first action. So does a reset of the original TCP socket there.

A quiet or closing window that delivered fewer records than its length calls for gives ERROR.

## A run that stopped early

A run that stopped early gives ERROR in the closing window, because nothing was measured there, and in the step it stopped in, unless the records up to the stop already show a FAIL. A step before it gives ERROR instead of PASS when a record or datagram sent in it was still on its way at the stop. What happens while Networka undoes the changes of a stopped run is not judged. A run saved by a build that did not mark the end of its actions is judged up to the moment Networka ended the measurement instead.

## Missing records and resets

Missing or damaged worker records and UDP socket overflow give ERROR in every step of that transport stream. So does a reset or a wrong datagram that a worker records after the end of measurement. A reset during the cleanup of a stopped run is ignored.

A recorded reset of the original TCP socket gives FAIL in the step where it happened. The steps before it keep their own verdict, except that a step gives ERROR instead of PASS when a record sent in it was unread at the reset and still within its arrival deadline. The steps after it are ERROR for that transport stream, because it measured nothing there. A reset that a worker first saw when it woke from a stretch that began in an earlier step gives ERROR from that step on, because the step of the reset is unknown.

## Worker lifetime

A worker stops by itself when Networka exits without stopping it, or after one hour. Either gives ERROR in every step of its transport stream, so a test with transport streams has to end within the hour.
