// Run using the JRE 8 Nashorn shell with Digital.jar on the Java class path.
var Circuit = Java.type('de.neemann.digital.draw.elements.Circuit');
var ElementLibrary = Java.type('de.neemann.digital.draw.library.ElementLibrary');
var ShapeFactory = Java.type('de.neemann.digital.draw.shapes.ShapeFactory');
var NetList = Java.type('de.neemann.digital.draw.model.NetList');
var IdentityHashMap = Java.type('java.util.IdentityHashMap');
var Keys = Java.type('de.neemann.digital.core.element.Keys');
var Custom = Java.type('de.neemann.digital.draw.library.ElementTypeDescriptionCustom');
var Files = Java.type('java.nio.file.Files');
var Paths = Java.type('java.nio.file.Paths');
var UTF8 = Java.type('java.nio.charset.StandardCharsets').UTF_8;

function point(vector) {
    return [vector.x, vector.y];
}

function ports(circuit) {
    var result = [];
    var entries = circuit.getElements().iterator();
    while (entries.hasNext()) {
        var element = entries.next();
        var kind = String(element.getElementName());
        if (kind === 'In' || kind === 'Clock' || kind === 'Out') {
            var attrs = element.getElementAttributes();
            result.push({name: String(attrs.getLabel()), direction: kind === 'Out' ? 'output' : 'input',
                clock: kind === 'Clock', bits: kind === 'Clock' ? 1 : Number(attrs.get(Keys.BITS)),
                number: String(attrs.get(Keys.PINNUMBER))});
        }
    }
    return result;
}

function dependencies(circuit, sheet, library, root, stock, parent, active, files, stockFiles, instances) {
    if (parent.length >= 128 || active.put(circuit, true) !== null)
        throw new Error('Recursive circuit at ' + parent.join('/'));
    var labels = Object.create(null);
    var siblings = circuit.getElements().iterator();
    while (siblings.hasNext()) {
        var sibling = String(siblings.next().getElementAttributes().getLabel());
        labels[sibling] = (labels[sibling] || 0) + 1;
    }
    var entries = circuit.getElements().iterator();
    var index = -1;
    while (entries.hasNext()) {
        var element = entries.next();
        index++;
        var kind = String(element.getElementName());
        if (!/\.dig$/i.test(kind)) continue;
        var custom = library.getElementType(kind);
        if (!(custom instanceof Custom)) continue;
        var path = custom.getFile().getCanonicalFile().toPath();
        var local = path.startsWith(root);
        var standard = !local && path.startsWith(stock);
        if (!local && !standard) throw new Error('Dependency is outside the circuit directory: ' + path);
        var key = String((standard ? stock : root).relativize(path)).replace(/\\/g, '/');
        var file = standard ? '@digital-lib/' + key : key;
        var signatures = standard ? stockFiles : files;
        if (!Object.prototype.hasOwnProperty.call(signatures, key)) signatures[key] = ports(custom.getCircuit());
        var child = custom.getResolvedCircuit(element.getElementAttributes());
        var pins = [];
        var entriesPins = element.getPins().iterator();
        while (entriesPins.hasNext()) {
            var pin = entriesPins.next();
            pins.push([String(pin.getName()), String(pin.getDirection()), point(pin.getPos().sub(element.getPos()))]);
        }
        var label = String(element.getElementAttributes().getLabel());
        var position = point(element.getPos());
        var instancePath = parent.concat(label && labels[label] === 1 ? label : '#' + index + '@' + position.join(','));
        instances.push({sheet: sheet, element: index, file: file, label: label,
            pos: position, instance_path: instancePath, parameters: String(element.getElementAttributes().get(Keys.GENERIC)),
            ports: ports(child), pins: pins});
        dependencies(child, file, library, root, stock, instancePath, active, files, stockFiles, instances);
    }
    active.remove(circuit);
}

var input = Paths.get(String(arguments[0])).toRealPath();
var root = arguments.length === 4 ? Paths.get(String(arguments[3])).toRealPath() : input.getParent();
var library = new ElementLibrary();
library.setRootFilePath(root.toFile());
var circuit = Circuit.loadCircuit(input.toFile(), new ShapeFactory(library, true));
var nets = new NetList(circuit);
var netIds = new IdentityHashMap();
var elements = [];
var iterator = circuit.getElements().iterator();

while (iterator.hasNext()) {
    var element = iterator.next();
    var pins = [];
    var pinIterator = element.getPins().iterator();
    while (pinIterator.hasNext()) {
        var pin = pinIterator.next();
        var net = nets.getNetOfPos(pin.getPos());
        if (net !== null && !netIds.containsKey(net)) netIds.put(net, netIds.size());
        pins.push({name: String(pin.getName()), pos: point(pin.getPos()),
            direction: String(pin.getDirection()), net: net === null ? null : Number(netIds.get(net))});
    }
    var bounds = element.getMinMax(false);
    var visible = element.getMinMax(true);
    elements.push({kind: String(element.getElementName()), label: String(element.getElementAttributes().getLabel()),
        rotate: Number(element.getRotate()), pos: point(element.getPos()),
        min: point(bounds.getMin()), max: point(bounds.getMax()), pins: pins,
        visual_bounds: [point(visible.getMin()), point(visible.getMax())]});
}

var wireNets = new IdentityHashMap();
var netIterator = nets.iterator();
while (netIterator.hasNext()) {
    var net = netIterator.next();
    if (!netIds.containsKey(net)) netIds.put(net, netIds.size());
    var segments = net.getWires();
    if (segments === null) continue;
    var netWires = segments.iterator();
    while (netWires.hasNext()) wireNets.put(netWires.next(), netIds.get(net));
}
var wires = [];
var wireIterator = circuit.getWires().iterator();
while (wireIterator.hasNext()) {
    var wire = wireIterator.next();
    wires.push({a: point(wire.p1), b: point(wire.p2), net: wireNets.containsKey(wire) ? Number(wireNets.get(wire)) : -1});
}
var files = Object.create(null);
var stockFiles = Object.create(null);
var stock = ElementLibrary.getLibPath().getCanonicalFile().toPath();
var instances = [];
if (arguments.length >= 3 && String(arguments[2]) === '--project')
    dependencies(circuit, '', library, root, stock, [], new IdentityHashMap(), files, stockFiles, instances);
var snapshot = {elements: elements, wires: wires, dependencies: files, instances: instances,
    library_dependencies: stockFiles, library_root: String(stock)};
Files.write(Paths.get(String(arguments[1])), new java.lang.String(JSON.stringify(snapshot, null, 2)).getBytes(UTF8));
