import assert from 'node:assert/strict';
import test from 'node:test';
import { clientsInParts, labAddress, selectCandidate } from './acceptance.mjs';

const address = (ip, type = 'udp', port = 5540) => ({ ip, type, port });
const bridge = (addresses, CM = 1) => ({ CM, addresses });

test('only the named internal IPv6 bridge is eligible for commissioning', () => {
    const expected = 'fd39:1::10';
    const device = bridge([address('192.0.2.1'), address('fd39:1:0::10'), address(expected, 'tcp')]);
    assert.equal(labAddress('FD39:1:0:0:0:0:0:10'), expected);
    assert.deepEqual(selectCandidate([bridge([address('fd39:1::20')]), device], expected), {
        ...device,
        addresses: [device.addresses[1]],
    });
});

test('an IPv4 fallback, public address, wrong port, or ambiguous advertisement is denied', () => {
    for (const unsafe of ['192.0.2.1', 'fe80::10', '2001:db8::10', '::1', 'ff02::fb']) {
        assert.throws(() => labAddress(unsafe));
    }
    const expected = 'fd39:1::10';
    const exact = bridge([address(expected)]);
    for (const candidates of [
        [],
        [bridge([address(expected, 'tcp')])],
        [bridge([address(expected, 'udp', 8443)])],
        [bridge([address(expected)], 0)],
        [exact, exact],
    ]) {
        assert.throws(() => selectCandidate(candidates, expected));
    }
});

test('finds the light or switch beneath the bridge aggregator endpoint', () => {
    const onOff = { id: 6 };
    const switchClient = { read: true };
    const endpoint = (children, client) => ({
        parts: new Map(children.map((child, index) => [index, child])),
        getClusterClient: (cluster) => cluster === onOff ? client : undefined,
    });
    const aggregator = endpoint([endpoint([], switchClient), endpoint([], undefined)]);
    assert.deepEqual(clientsInParts([aggregator], onOff), [switchClient]);
});
