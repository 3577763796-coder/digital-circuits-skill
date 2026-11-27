// Run using the JRE 8 Nashorn shell with Digital.jar on the Java class path.
var CircuitLoader = Java.type('de.neemann.digital.cli.CircuitLoader');
var NetList = Java.type('de.neemann.digital.draw.model.NetList');
var IdentityHashMap = Java.type('java.util.IdentityHashMap');
var Files = Java.type('java.nio.file.Files');
var Paths = Java.type('java.nio.file.Paths');
var UTF8 = Java.type('java.nio.charset.StandardCharsets').UTF_8;

function point(vector) {
    return [vector.x, vector.y];
}

var circuit = new CircuitLoader(String(arguments[0]), true).getCircuit();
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
    elements.push({kind: String(element.getElementName()), label: String(element.getElementAttributes().getLabel()),
        rotate: Number(element.getRotate()), pos: point(element.getPos()),
        min: point(bounds.getMin()), max: point(bounds.getMax()), pins: pins});
}

Files.write(Paths.get(String(arguments[1])), new java.lang.String(JSON.stringify(elements, null, 2)).getBytes(UTF8));
