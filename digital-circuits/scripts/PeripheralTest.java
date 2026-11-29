import de.neemann.digital.cli.CircuitLoader;
import de.neemann.digital.core.Model;
import de.neemann.digital.core.ObservableValue;
import de.neemann.digital.core.Signal;
import de.neemann.digital.core.element.Keys;
import de.neemann.digital.core.memory.DataField;
import de.neemann.digital.core.memory.RAMInterface;
import de.neemann.digital.core.wiring.Clock;
import de.neemann.digital.draw.model.ModelCreator;
import de.neemann.digital.draw.model.ModelEntry;
import de.neemann.digital.gui.components.graphics.GraphicCard;
import de.neemann.digital.gui.components.terminal.Keyboard;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.List;
import java.util.Queue;
import java.util.Set;
import java.util.function.Function;

/** Runs declarative peripheral scenarios against a fresh Digital model for each case. */
public final class PeripheralTest {
    private static final Set<String> STEP_FIELDS =
            Set.of("keys", "inputs", "ticks", "consumed", "ram", "pixels", "screen_zero");

    private static void require(boolean condition, String message) {
        if (!condition)
            throw new IllegalArgumentException(message);
    }

    private static void fields(JSONObject object, Set<String> allowed) {
        for (String key : object.keySet())
            require(allowed.contains(key), "Unknown field: " + key);
    }

    private static long word(Object value, String context) {
        require(value instanceof Number && value.toString().matches("[0-9]+"),
                context + " must be an unsigned JSON integer.");
        try {
            return Long.parseUnsignedLong(value.toString());
        } catch (NumberFormatException error) {
            throw new IllegalArgumentException(context + " exceeds 64 bits.");
        }
    }

    private static int integer(Object value, String context) {
        long n = word(value, context);
        require(n >= 0 && n <= Integer.MAX_VALUE, context + " exceeds the supported range.");
        return (int) n;
    }

    private static void equal(long expected, long actual, String context) {
        require(expected == actual, context + ": expected " + Long.toUnsignedString(expected)
                + ", observed " + Long.toUnsignedString(actual) + ".");
    }

    private static <T> T select(List<T> choices, String label, Function<T, String> name, String type) {
        List<T> matches = new ArrayList<>();
        for (T choice : choices)
            if (label == null || label.equals(name.apply(choice)))
                matches.add(choice);
        require(matches.size() == 1, "Expected one " + type + (label == null ? "" : " labelled '" + label + "'")
                + ", found " + matches.size() + ".");
        return matches.get(0);
    }

    private static ModelEntry element(ModelCreator creator, Class<?> type, String label, boolean ram) {
        List<ModelEntry> choices = new ArrayList<>();
        for (ModelEntry entry : creator) {
            Object component = entry.getElement();
            if (type.isInstance(component) && (!ram || !(component instanceof GraphicCard)))
                choices.add(entry);
        }
        return select(choices, label, entry -> entry.getVisualElement().getElementAttributes().getLabel(),
                ram ? "RAM" : type.getSimpleName());
    }

    private static ObservableValue clock(Model model, String label) {
        if (label == null)
            return select(model.getClocks(), null, Clock::getLabel, "Clock").getClockOutput();
        List<ObservableValue> signals = new ArrayList<>();
        for (Clock candidate : model.getClocks())
            if (label.equals(candidate.getLabel()))
                signals.add(candidate.getClockOutput());
        for (Signal input : model.getInputs())
            if (label.equals(input.getName()) && !signals.contains(input.getValue()))
                signals.add(input.getValue());
        require(signals.size() == 1 && signals.get(0).getBits() == 1,
                "Expected one single-bit clock named '" + label + "'.");
        return signals.get(0);
    }

    private static final class KeyQueue implements Keyboard.KeyboardInterface {
        private final Queue<Integer> pending = new ArrayDeque<>();
        private int consumed;

        private void add(int code) {
            require(code > 0 && code <= 65535 && (code < 0xd800 || code > 0xdfff),
                    "Key codes must be nonzero 16-bit character codes.");
            pending.add(code);
        }

        void append(Object keys) {
            if (keys instanceof String) {
                ((String) keys).codePoints().forEach(this::add);
            } else {
                require(keys instanceof JSONArray, "keys must be a string or an array of character codes.");
                JSONArray codes = (JSONArray) keys;
                for (int i = 0; i < codes.length(); i++)
                    add(integer(codes.get(i), "Key code"));
            }
        }

        @Override public int getChar() {
            return pending.isEmpty() ? 0 : pending.peek();
        }

        @Override public void deleteFirstChar() {
            if (pending.poll() != null)
                consumed++;
        }
    }

    private static final class Display {
        private final String label;
        private final int width;
        private final int height;
        private final int base;
        private final GraphicCard card;

        Display(ModelCreator creator, JSONObject description) {
            fields(description, Set.of("label", "width", "height", "base"));
            label = description.getString("label");
            ModelEntry entry = element(creator, GraphicCard.class, label, false);
            card = (GraphicCard) entry.getElement();
            var attrs = entry.getVisualElement().getElementAttributes();
            width = integer(description.get("width"), "Screen width");
            height = integer(description.get("height"), "Screen height");
            base = integer(description.has("base") ? description.get("base") : 0, "Screen address base");
            equal(width, attrs.get(Keys.GRAPHIC_WIDTH), "Screen '" + label + "' width");
            equal(height, attrs.get(Keys.GRAPHIC_HEIGHT), "Screen '" + label + "' height");
            require(base + (long) width * height <= card.getSize(), "Screen rectangle exceeds its memory.");
        }

        int pixels(JSONArray rows) {
            require(rows.length() == height, "Expected " + height + " pixel rows.");
            DataField memory = card.getMemory();
            for (int y = 0; y < height; y++) {
                JSONArray row = rows.getJSONArray(y);
                require(row.length() == width, "Pixel row " + y + " needs " + width + " values.");
                for (int x = 0; x < width; x++) {
                    int address = base + y * width + x;
                    String location = "Screen '" + label + "' pixel (" + x + ", " + y + "), address " + address;
                    equal(word(row.get(x), location), memory.getDataWord(address), location);
                }
            }
            return Math.multiplyExact(width, height);
        }

        int zeroRanges(JSONArray ranges) {
            int checked = 0;
            DataField memory = card.getMemory();
            for (int i = 0; i < ranges.length(); i++) {
                JSONObject range = ranges.getJSONObject(i);
                fields(range, Set.of("start", "count"));
                int start = integer(range.get("start"), "Screen range start");
                int count = integer(range.get("count"), "Screen range count");
                require(start + (long) count <= card.getSize(), "Screen range exceeds its memory.");
                for (int offset = 0; offset < count; offset++)
                    equal(0, memory.getDataWord(start + offset), "Screen '" + label + "' address " + (start + offset));
                checked = Math.addExact(checked, count);
            }
            return checked;
        }
    }

    private static int checkRam(ModelCreator creator, JSONObject expectations) {
        int checked = 0;
        for (String label : expectations.keySet()) {
            RAMInterface ram = (RAMInterface) element(creator, RAMInterface.class, label, true).getElement();
            JSONObject words = expectations.getJSONObject(label);
            for (String key : words.keySet()) {
                require(key.matches("0|[1-9][0-9]*"), "RAM addresses must be decimal: " + key);
                int address = Integer.parseInt(key);
                require(address < ram.getSize(), "RAM '" + label + "' address " + key + " exceeds its capacity.");
                String location = "RAM '" + label + "' address " + key;
                equal(word(words.get(key), location), ram.getMemory().getDataWord(address), location);
                checked++;
            }
        }
        return checked;
    }

    private static int runCase(String circuit, JSONObject spec, JSONObject scenario) throws Exception {
        fields(scenario, Set.of("name", "steps"));
        String name = scenario.getString("name");
        JSONArray steps = scenario.getJSONArray("steps");
        CircuitLoader loader = new CircuitLoader(circuit);
        ModelCreator creator = new ModelCreator(loader.getCircuit(), loader.getLibrary());
        Model model = creator.createModel(false);
        KeyQueue keys = new KeyQueue();
        int checked = 0;
        int index = 0;
        try {
            Keyboard keyboard = spec.has("keyboard") ? (Keyboard) element(creator, Keyboard.class,
                    spec.getString("keyboard"), false).getElement() : null;
            if (keyboard != null)
                keyboard.setKeyboard(keys);
            Display screen = spec.has("screen") ? new Display(creator, spec.getJSONObject("screen")) : null;
            ObservableValue clock = null;
            model.init(false);
            for (; index < steps.length(); index++) {
                JSONObject step = steps.getJSONObject(index);
                fields(step, STEP_FIELDS);
                if (step.has("keys")) {
                    require(keyboard != null, "Configure a keyboard to queue keys.");
                    keys.append(step.get("keys"));
                    keyboard.writeOutputs();
                }
                if (step.has("inputs")) {
                    JSONObject inputs = step.getJSONObject("inputs");
                    for (String label : inputs.keySet()) {
                        ObservableValue input = select(model.getInputs(), label, Signal::getName, "input").getValue();
                        long value = word(inputs.get(label), "Input '" + label + "'");
                        require(64 - Long.numberOfLeadingZeros(value) <= input.getBits(),
                                "Input '" + label + "' exceeds its width.");
                        input.setValue(value);
                    }
                }
                model.doStep(false);
                int ticks = integer(step.has("ticks") ? step.get("ticks") : 0, "Clock ticks");
                if (ticks > 0 && clock == null) {
                    clock = clock(model, spec.has("clock") ? spec.getString("clock") : null);
                    clock.setBool(false);
                    model.doStep(false);
                }
                for (int i = 0; i < ticks; i++) {
                    clock.setBool(true);
                    model.doStep(false);
                    clock.setBool(false);
                    model.doStep(false);
                }
                if (step.has("consumed")) {
                    require(keyboard != null, "Configure a keyboard to check consumed keys.");
                    equal(integer(step.get("consumed"), "Consumed keys"), keys.consumed, "Consumed keys");
                    checked++;
                }
                if (step.has("ram"))
                    checked += checkRam(creator, step.getJSONObject("ram"));
                if (step.has("pixels") || step.has("screen_zero")) {
                    require(screen != null, "Configure a screen to check its memory.");
                    if (step.has("pixels"))
                        checked += screen.pixels(step.getJSONArray("pixels"));
                    if (step.has("screen_zero"))
                        checked += screen.zeroRanges(step.getJSONArray("screen_zero"));
                }
            }
            require(checked > 0, "Expected at least one peripheral assertion.");
            System.out.println(name + ": passed (" + checked + " checked values)");
            return checked;
        } catch (IllegalArgumentException | JSONException error) {
            throw new IllegalArgumentException(name + ", step " + (index + 1) + ": " + error.getMessage(), error);
        } finally {
            model.close();
        }
    }

    public static void main(String[] args) throws Exception {
        try {
            JSONObject spec = new JSONObject(Files.readString(Path.of(args[1])));
            fields(spec, Set.of("keyboard", "clock", "screen", "cases"));
            JSONArray cases = spec.getJSONArray("cases");
            require(cases.length() > 0, "Provide at least one peripheral scenario.");
            long checked = 0;
            for (int i = 0; i < cases.length(); i++)
                checked += runCase(args[0], spec, cases.getJSONObject(i));
            System.out.println("Peripheral scenarios passed: " + cases.length() + " cases, " + checked + " checked values.");
        } catch (IllegalArgumentException | JSONException error) {
            System.err.println(error.getMessage());
            System.exit(1);
        }
    }
}
