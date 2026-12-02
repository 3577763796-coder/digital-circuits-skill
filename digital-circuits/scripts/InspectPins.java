import de.neemann.digital.core.element.Keys;
import de.neemann.digital.draw.elements.Circuit;
import de.neemann.digital.draw.elements.Pin;
import de.neemann.digital.draw.elements.VisualElement;
import de.neemann.digital.draw.elements.Wire;
import de.neemann.digital.draw.graphics.GraphicMinMax;
import de.neemann.digital.draw.graphics.Vector;
import de.neemann.digital.draw.library.ElementLibrary;
import de.neemann.digital.draw.library.ElementTypeDescriptionCustom;
import de.neemann.digital.draw.model.Net;
import de.neemann.digital.draw.model.NetList;
import de.neemann.digital.draw.shapes.ShapeFactory;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.IdentityHashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONObject;

/** JDK 11+ source launcher for the same Digital pin snapshot as inspect_pins.js. */
public final class InspectPins {
    private static JSONArray point(Vector vector) {
        return new JSONArray().put(vector.x).put(vector.y);
    }

    private static JSONArray ports(Circuit circuit) {
        JSONArray ports = new JSONArray();
        for (VisualElement element : circuit.getElements()) {
            String kind = element.getElementName();
            if (kind.equals("In") || kind.equals("Clock") || kind.equals("Out")) {
                int bits = kind.equals("Clock") ? 1 : element.getElementAttributes().get(Keys.BITS);
                ports.put(new JSONObject().put("name", element.getElementAttributes().getLabel())
                        .put("direction", kind.equals("Out") ? "output" : "input")
                        .put("clock", kind.equals("Clock"))
                        .put("bits", bits)
                        .put("number", element.getElementAttributes().get(Keys.PINNUMBER)));
            }
        }
        return ports;
    }

    private static void dependencies(Circuit circuit, String sheet, ElementLibrary library, Path root, Path stock,
                                     List<String> parent, Map<Circuit, Boolean> active, JSONObject files,
                                     JSONObject stockFiles, JSONArray instances) throws Exception {
        if (parent.size() >= 128 || active.put(circuit, true) != null)
            throw new IllegalArgumentException("Recursive circuit at " + String.join("/", parent));
        Map<String, Integer> labels = new HashMap<>();
        for (VisualElement element : circuit.getElements())
            labels.merge(element.getElementAttributes().getLabel(), 1, Integer::sum);
        int index = -1;
        for (VisualElement element : circuit.getElements()) {
            index++;
            if (!element.getElementName().toLowerCase(java.util.Locale.ROOT).endsWith(".dig"))
                continue;
            var type = library.getElementType(element.getElementName());
            if (!(type instanceof ElementTypeDescriptionCustom))
                continue;
            var custom = (ElementTypeDescriptionCustom) type;
            Path path = custom.getFile().getCanonicalFile().toPath();
            boolean local = path.startsWith(root);
            boolean standard = !local && path.startsWith(stock);
            if (!local && !standard)
                throw new IllegalArgumentException("Dependency is outside the circuit directory: " + path);
            String key = (standard ? stock : root).relativize(path).toString().replace('\\', '/');
            String file = standard ? "@digital-lib/" + key : key;
            JSONObject signatures = standard ? stockFiles : files;
            if (!signatures.has(key))
                signatures.put(key, ports(custom.getCircuit()));
            Circuit child = custom.getResolvedCircuit(element.getElementAttributes());
            String label = element.getElementAttributes().getLabel();
            List<String> instancePath = new ArrayList<>(parent);
            instancePath.add(!label.isEmpty() && labels.get(label) == 1 ? label
                    : "#" + index + "@" + element.getPos().x + "," + element.getPos().y);
            JSONArray pins = new JSONArray();
            for (Pin pin : element.getPins())
                pins.put(new JSONArray().put(pin.getName()).put(pin.getDirection().toString())
                        .put(point(pin.getPos().sub(element.getPos()))));
            instances.put(new JSONObject().put("sheet", sheet).put("element", index).put("file", file)
                    .put("label", label).put("pos", point(element.getPos()))
                    .put("instance_path", new JSONArray(instancePath))
                    .put("parameters", element.getElementAttributes().get(Keys.GENERIC))
                    .put("ports", ports(child)).put("pins", pins));
            dependencies(child, file, library, root, stock, instancePath, active, files, stockFiles, instances);
        }
        active.remove(circuit);
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 2 || args.length > 4) {
            throw new IllegalArgumentException("Expected an input, output, optional mode and library root.");
        }
        Path input = Path.of(args[0]).toRealPath();
        Path root = args.length == 4 ? Path.of(args[3]).toRealPath() : input.getParent();
        ElementLibrary library = new ElementLibrary();
        library.setRootFilePath(root.toFile());
        Circuit circuit = Circuit.loadCircuit(input.toFile(), new ShapeFactory(library, true));
        NetList nets = new NetList(circuit);
        Map<Net, Integer> netIds = new IdentityHashMap<>();
        JSONArray elements = new JSONArray();

        for (VisualElement element : circuit.getElements()) {
            JSONArray pins = new JSONArray();
            for (Pin pin : element.getPins()) {
                Net net = nets.getNetOfPos(pin.getPos());
                Object id = net == null ? JSONObject.NULL : netIds.computeIfAbsent(net, key -> netIds.size());
                pins.put(new JSONObject().put("name", pin.getName()).put("pos", point(pin.getPos()))
                        .put("direction", pin.getDirection().toString()).put("net", id));
            }
            GraphicMinMax bounds = element.getMinMax(false);
            GraphicMinMax visible = element.getMinMax(true);
            elements.put(new JSONObject().put("kind", element.getElementName())
                    .put("label", element.getElementAttributes().getLabel()).put("rotate", element.getRotate())
                    .put("pos", point(element.getPos())).put("min", point(bounds.getMin()))
                    .put("max", point(bounds.getMax())).put("pins", pins)
                    .put("visual_bounds", new JSONArray().put(point(visible.getMin())).put(point(visible.getMax()))));
        }

        Map<Wire, Integer> wireNets = new IdentityHashMap<>();
        for (Net net : nets) {
            int id = netIds.computeIfAbsent(net, key -> netIds.size());
            if (net.getWires() != null)
                for (Wire wire : net.getWires())
                    wireNets.put(wire, id);
        }
        JSONArray wires = new JSONArray();
        for (Wire wire : circuit.getWires())
            wires.put(new JSONObject().put("a", point(wire.p1)).put("b", point(wire.p2))
                    .put("net", wireNets.getOrDefault(wire, -1)));
        JSONObject files = new JSONObject();
        JSONObject stockFiles = new JSONObject();
        Path stock = ElementLibrary.getLibPath().getCanonicalFile().toPath();
        JSONArray instances = new JSONArray();
        if (args.length >= 3 && args[2].equals("--project"))
            dependencies(circuit, "", library, root, stock, List.of(), new IdentityHashMap<>(),
                         files, stockFiles, instances);
        JSONObject snapshot = new JSONObject().put("elements", elements).put("wires", wires)
                .put("dependencies", files).put("instances", instances)
                .put("library_dependencies", stockFiles).put("library_root", stock.toString());
        Files.writeString(Path.of(args[1]), snapshot.toString(2) + "\n", StandardCharsets.UTF_8);
    }
}
