/** Commission and control the single synthetic Home Assistant device on an isolated IPv6 link. */
import assert from 'node:assert/strict';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { isIPv6 } from 'node:net';
import { networkInterfaces } from 'node:os';
import { setTimeout as delay } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

const MATTER_PORT = 5540;
const BASE = '/commission';

export function labAddress(value) {
    assert(typeof value === 'string' && /^fd[0-9a-f]{2}:/i.test(value) && isIPv6(value),
        'Expected a dedicated IPv6 ULA for the Matter lab');
    return new URL(`http://[${value}]/`).hostname.slice(1, -1);
}

function bridgeAddresses(device, wanted) {
    return device.addresses.filter(({ type, ip, port }) =>
        type === 'udp' && port === MATTER_PORT && typeof ip === 'string' &&
        /^fd[0-9a-f]{2}:/i.test(ip) && isIPv6(ip) && labAddress(ip) === wanted,
    );
}

export function selectCandidate(devices, expected) {
    const wanted = labAddress(expected);
    const matching = devices.flatMap((device) => {
        const addresses = bridgeAddresses(device, wanted);
        return device.CM > 0 && addresses.length ? [{ ...device, addresses }] : [];
    });
    assert.equal(matching.length, 1, 'Expected one commissionable bridge from the approved IPv6 ULA');
    return matching[0];
}

export function clientsInParts(parts, cluster) {
    const clients = [];
    for (const endpoint of parts) {
        const client = endpoint.getClusterClient(cluster);
        if (client) clients.push(client);
        clients.push(...clientsInParts(endpoint.parts.values(), cluster));
    }
    return clients;
}

async function waitFor(check, description, seconds = 35) {
    const deadline = Date.now() + seconds * 1000;
    do {
        if (await check()) return;
        await delay(250);
    } while (Date.now() < deadline);
    throw new Error(description);
}

async function main() {
    const [phase, name, workerIp, bridgeIp, ...extra] = process.argv.slice(2);
    assert(extra.length === 0 && ['commission', 'resume'].includes(phase),
        'Expected commission or resume, interface, commissioner ULA and bridge ULA');
    const local = labAddress(workerIp);
    const bridge = labAddress(bridgeIp);
    assert.notEqual(local, bridge);
    assert((networkInterfaces()[name] ?? []).some(({ address, family }) =>
        family === 'IPv6' && isIPv6(address) && /^fd[0-9a-f]{2}:/i.test(address) && labAddress(address) === local,
    ), 'The commissioner ULA is not assigned to the requested interface');

    await import('@matter/nodejs');
    const { ChannelType, Environment, Logger, LogLevel, Seconds } = await import('@matter/main');
    const { ScannerSet } = await import('@matter/main/protocol');
    const { ManualPairingCodeCodec } = await import('@matter/main/types');
    const { OnOff } = await import('@matter/main/clusters');
    const { CommissioningController } = await import('@project-chip/matter.js');
    Logger.defaultLogLevel = LogLevel.ERROR;
    const storage = `${BASE}/state`;
    await mkdir(storage, { recursive: true, mode: 0o700 });
    const environment = Environment.default;
    environment.vars.set('storage.path', storage);
    environment.vars.set('mdns.networkInterface', name);
    environment.vars.set('mdns.ipv4', false);
    const controller = new CommissioningController({
        adminFabricLabel: 'HassFleet isolated lab',
        environment: { environment, id: 'hassfleet-matter-lab' },
        listeningAddressIpv6: local,
        autoConnect: false,
        autoSubscribe: false,
    });
    controller.initialize(true);
    const receiptPath = `${storage}/peer.json`;
    let pairingCode;
    let passcode;
    let step = 'start the dedicated IPv6 commissioner';
    try {
        await controller.start();
        let id;
        if (phase === 'commission') {
            assert.equal(controller.getCommissionedNodes().length, 0, 'Expected fresh commissioner storage');
            step = 'decode disposable pairing material';
            const material = JSON.parse(await readFile(`${BASE}/pairing.json`, 'utf8'));
            assert(typeof material.manualPairingCode === 'string' && /^\d{11}$/.test(material.manualPairingCode));
            pairingCode = material.manualPairingCode;
            const decoded = ManualPairingCodeCodec.decode(pairingCode);
            passcode = decoded.passcode;
            assert(Number.isInteger(decoded.shortDiscriminator));
            const identifier = { shortDiscriminator: decoded.shortDiscriminator };
            const capabilities = { onIpNetwork: true, ble: false };
            step = 'discover the pinned app via IPv6 mDNS';
            const candidates = await controller.discoverCommissionableDevices(identifier, capabilities, undefined, Seconds(12));
            const device = selectCandidate(candidates, bridge);
            console.log('PASS IPv6 mDNS discovered the isolated Matter Hub on UDP 5540');
            step = 'commission the uniquely discovered IPv6 bridge';
            id = await controller.commissionNode({
                commissioning: {},
                discovery: { commissionableDevice: device, discoveryCapabilities: capabilities },
                passcode,
            }, { connectNodeAfterCommissioning: false });
            await writeFile(receiptPath, String(id), { flag: 'wx', mode: 0o600 });
            console.log('PASS Matter commissioner added the bridge to its lab fabric');
        } else {
            step = 'load the retained fabric and exact commissioned node';
            const original = await readFile(receiptPath, 'utf8');
            const nodes = controller.getCommissionedNodes();
            assert.equal(nodes.length, 1, 'Saved fabric must hold the one commissioned bridge');
            [id] = nodes;
            assert.equal(String(id), original, 'The saved bridge identity changed');
            step = 'rediscover the operational bridge via IPv6 mDNS after restart';
            const scanner = controller.node.env.get(ScannerSet).scannerFor(ChannelType.UDP);
            assert(scanner, 'The commissioner has no UDP scanner');
            const operational = await scanner.findOperationalDevice(controller.fabric, id, Seconds(15), true);
            assert(operational && bridgeAddresses(operational, bridge).length > 0,
                'The retained Matter identity did not reappear on the isolated IPv6 address');
            console.log('PASS IPv6 mDNS rediscovered the same operational Matter identity after restart');
        }
        step = 'establish a secure session to the commissioned bridge';
        const node = await controller.getNode(id);
        node.connect({ autoSubscribe: false });
        await waitFor(() => node.isConnected && node.remoteInitializationDone, 'No active Matter connection');
        assert(controller.getActiveSessionInformation().some((session) =>
            session.secure && session.peerNodeId === id,
        ), 'The node lacks a secure Matter session');

        step = 'read and control the one bridged switch';
        const clients = clientsInParts(node.parts.values(), OnOff.Cluster);
        assert.equal(clients.length, 1, 'Expected exactly one Matter OnOff endpoint');
        const [onOff] = clients;
        const shouldTurnOn = phase === 'commission';
        assert.equal(await onOff.attributes.onOff.get(true), !shouldTurnOn, 'Unexpected initial OnOff value');
        if (shouldTurnOn) await onOff.commands.on();
        else await onOff.commands.off();
        await waitFor(async () => await onOff.attributes.onOff.get(true) === shouldTurnOn,
            'The remote OnOff attribute did not match the command', 12);
        console.log(shouldTurnOn
            ? 'PASS Matter OnOff read and turn-on succeeded on the commissioned endpoint'
            : 'PASS retained fabric reconnected after restart and changed the same endpoint to off');
    } catch (error) {
        let message = String(error.message).slice(0, 500);
        for (const secret of [pairingCode, passcode]) {
            if (secret !== undefined) message = message.replaceAll(String(secret), '[redacted]');
        }
        throw new Error(`${step}: ${message}`);
    } finally {
        await controller.close();
    }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    main().catch((error) => {
        console.error(`FAIL Matter acceptance: ${error.message}`);
        process.exitCode = 1;
    });
}
