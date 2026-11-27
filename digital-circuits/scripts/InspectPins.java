import de.neemann.digital.cli.CircuitLoader;
import de.neemann.digital.draw.elements.Circuit;
import de.neemann.digital.draw.elements.Pin;
import de.neemann.digital.draw.elements.VisualElement;
import de.neemann.digital.draw.graphics.GraphicMinMax;
import de.neemann.digital.draw.graphics.Vector;
import de.neemann.digital.draw.model.Net;
import de.neemann.digital.draw.model.NetList;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.IdentityHashMap;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONObject;

/** JDK 11+ source launcher for the same Digital pin snapshot as inspect_pins.js. */
public final class InspectPins {
    private static JSONArray point(Vector vector) {
        return new JSONArray().put(vector.x).put(vector.y);
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 2) {
            throw new IllegalArgumentException("Expected a .dig input and JSON output path.");
        }
        Circuit circuit = new CircuitLoader(args[0], true).getCircuit();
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
            elements.put(new JSONObject().put("kind", element.getElementName())
                    .put("label", element.getElementAttributes().getLabel()).put("rotate", element.getRotate())
                    .put("pos", point(element.getPos())).put("min", point(bounds.getMin()))
                    .put("max", point(bounds.getMax())).put("pins", pins));
        }

        Files.writeString(Path.of(args[1]), elements.toString(2) + "\n", StandardCharsets.UTF_8);
    }
}
