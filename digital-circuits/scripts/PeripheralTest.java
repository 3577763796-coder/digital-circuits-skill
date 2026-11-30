import de.neemann.digital.cli.CircuitLoader;
import de.neemann.digital.FileLocator;
import de.neemann.digital.core.Model;
import de.neemann.digital.core.ObservableValue;
import de.neemann.digital.core.Signal;
import de.neemann.digital.core.element.Keys;
import de.neemann.digital.core.memory.DataField;
import de.neemann.digital.core.memory.importer.Importer;
import de.neemann.digital.core.memory.rom.ROMInterface;
import de.neemann.digital.core.memory.RAMInterface;
import de.neemann.digital.core.wiring.Clock;
import de.neemann.digital.draw.model.ModelCreator;
import de.neemann.digital.draw.model.ModelEntry;
import de.neemann.digital.draw.elements.VisualElement;
import de.neemann.digital.gui.components.graphics.GraphicCard;
import de.neemann.digital.gui.components.terminal.Keyboard;
import de.neemann.digital.gui.ProgramMemoryLoader;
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
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Function;

/** Runs declarative peripheral scenarios against a fresh Digital model for each case. */
public final class PeripheralTest {
    private static final Set<String> STEP_FIELDS =
            Set.of("keys", "inputs", "ticks", "consumed", "ram", "pixels", "screen_zero", "signals", "until", "phases");
    private static final Set<String> PHASES = Set.of("before", "rising", "falling");

    private static void require(boolean condition, String message) {
        if (!condition)
            throw new IllegalArgumentException(message);
    }

    private static void fields(JSONObject object, Set<String> allowed) {
        for (String key : object.keySet())
            require(allowed.contains(key), "Unknown field: " + key);
    }

    private static long word(Object value, String context) {
        String literal = value.toString();
        boolean hex = value instanceof String && literal.matches("0[xX][0-9a-fA-F]+");
        require(hex || (value instanceof Number && literal.matches("[0-9]+")),
                context + " must be an unsigned JSON integer or a 0x-prefixed string.");
        try {
            return hex ? Long.parseUnsignedLong(literal.substring(2), 16) : Long.parseUnsignedLong(literal);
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

    private static ObservableValue signal(Model model, String name) {
        List<ObservableValue> matches = new ArrayList<>();
        for (List<Signal> group : List.of(model.getSignals(), model.getInputs(), model.getOutputs()))
            for (Signal signal : group)
                if (name.equals(signal.getName()) && !matches.contains(signal.getValue()))
                    matches.add(signal.getValue());
        require(matches.size() == 1, "Expected one signal named '" + name + "', found " + matches.size() + ".");
        return matches.get(0);
    }

    private static boolean matches(ObservableValue signal, Object expected, String label) {
        long mask = -1L >>> (64 - signal.getBits());
        if (expected instanceof String && ((String) expected).equalsIgnoreCase("z"))
            return signal.getHighZ() == mask;
        return signal.getHighZ() == 0 && word(expected, "Signal '" + label + "'") == signal.getValue();
    }

    private static String observed(ObservableValue signal) {
        return signal.getHighZ() == 0 ? Long.toUnsignedString(signal.getValue()) : signal.getValueString();
    }

    private static final class Trace {
        private final Map<String, ObservableValue> watched = new LinkedHashMap<>();
        private final Queue<JSONObject> samples = new ArrayDeque<>();

        Trace(Model model, JSONArray names) {
            if (names != null)
                for (int i = 0; i < names.length(); i++) {
                    String name = names.getString(i);
                    watched.put(name, signal(model, name));
                }
        }

        void sample(int step, long tick, String phase) {
            if (watched.isEmpty())
                return;
            JSONObject values = new JSONObject();
            watched.forEach((name, value) -> values.put(name, observed(value)));
            if (samples.size() == 64)
                samples.remove();
            samples.add(new JSONObject().put("step", step).put("tick", tick).put("phase", phase).put("signals", values));
        }
    }

    private static Path programFile(Path root, JSONObject program) throws Exception {
        Path reference = Path.of(program.getString("file"));
        require(!reference.isAbsolute(), "Program image must be project-relative.");
        Path file = root.resolve(reference).toRealPath();
        require(file.startsWith(root) && Files.isRegularFile(file), "Program image must be a local file.");
        return file;
    }

    private static VisualElement prepareRom(CircuitLoader loader, JSONObject program) {
        if (program == null)
            return null;
        fields(program, Set.of("file", "big_endian", "rom", "word_bits", "highest_word"));
        if (!program.has("rom"))
            return null;
        String label = program.getString("rom");
        List<VisualElement> candidates = new ArrayList<>();
        for (VisualElement part : loader.getCircuit().getElements())
            if (Set.of("ROM", "ROMDualPort").contains(part.getElementName()))
                candidates.add(part);
        VisualElement rom = select(candidates, label, part -> part.getElementAttributes().getLabel(), "top-level ROM");
        var attrs = rom.getElementAttributes();
        if (program.has("word_bits"))
            equal(integer(program.get("word_bits"), "Program word width"), attrs.getBits(), "ROM '" + label + "' width");
        if (program.has("highest_word")) {
            long highest = word(program.get("highest_word"), "Highest program word address");
            long capacity = 1L << attrs.get(Keys.ADDR_BITS);
            require(Long.compareUnsigned(highest, capacity) < 0, "Program word address 0x"
                    + Long.toUnsignedString(highest, 16) + " exceeds ROM '" + label + "' capacity of " + capacity + " words.");
        }
        // This circuit is an in-memory test copy. Digital must not load a stale editor image before the test.
        attrs.set(Keys.AUTO_RELOAD_ROM, false);
        return rom;
    }

    private static void loadProgram(Path root, JSONObject program, ModelCreator creator, Model model,
                                    VisualElement rom) throws Exception {
        Path file = programFile(root, program);
        boolean big = program.optBoolean("big_endian", false);
        if (rom == null) {
            new ProgramMemoryLoader(file.toFile(), big).preInit(model);
            return;
        }
        for (ModelEntry entry : creator) {
            if (entry.getVisualElement() == rom && entry.getElement() instanceof ROMInterface) {
                var attrs = rom.getElementAttributes();
                ((ROMInterface) entry.getElement()).setData(Importer.read(file.toFile(), attrs.getBits(), big));
                return;
            }
        }
        throw new IllegalArgumentException("Digital did not instantiate the selected program ROM.");
    }

    private static int checkSignals(Model model, JSONObject expectedValues, String location) {
        for (String label : expectedValues.keySet()) {
            ObservableValue value = signal(model, label);
            Object expected = expectedValues.get(label);
            require(matches(value, expected, label), location + ": signal '" + label + "' expected " + expected
                    + ", observed " + observed(value) + ".");
        }
        return expectedValues.length();
    }

    private static final class Events {
        private final String name;
        private final String phase;
        private final JSONObject when;
        private final JSONArray expected;
        private long samples;
        private int seen;

        Events(JSONObject rule) {
            fields(rule, Set.of("name", "phase", "when", "expect"));
            name = rule.getString("name");
            phase = rule.optString("phase", "before");
            when = rule.getJSONObject("when");
            expected = rule.getJSONArray("expect");
            require(PHASES.contains(phase) && when.length() > 0, "Invalid event phase or empty trigger for '" + name + "'.");
        }

        int sample(Model model, String phaseNow, long tick) {
            if (!phase.equals(phaseNow))
                return 0;
            samples++;
            for (String label : when.keySet())
                if (!matches(signal(model, label), when.get(label), label))
                    return 0;
            String location = "Tick " + tick + " " + phase + ", event '" + name + "' #" + (seen + 1);
            require(seen < expected.length(), location + ": unexpected extra event at sample " + samples + ".");
            return 1 + checkSignals(model, expected.getJSONObject(seen++), location);
        }

        void finish() {
            String counts = "Event '" + name + "' (" + phase + "): " + samples + " samples, " + seen + " matches";
            require(samples > 0, counts + ". Run at least one tick at this phase.");
            require(seen == expected.length(), counts + ", expected " + expected.length() + " matches.");
            System.out.println(counts + ".");
        }
    }

    private static int checkPhase(Model model, JSONObject phases, List<Events> events, String phase, long tick) {
        int checked = phases.has(phase) ? checkSignals(model, phases.getJSONObject(phase), "Tick " + tick + " " + phase) : 0;
        for (Events event : events)
            checked += event.sample(model, phase, tick);
        return checked;
    }

    private static int runCase(String circuit, JSONObject spec, JSONObject scenario, JSONArray traces, Path programRoot) throws Exception {
        fields(scenario, Set.of("name", "steps", "program", "events"));
        String name = scenario.getString("name");
        JSONArray steps = scenario.getJSONArray("steps");
        int checked = 0;
        int index = 0;
        long elapsedTicks = 0;
        Trace trace = null;
        Model model = null;
        try {
            CircuitLoader loader = new CircuitLoader(circuit);
            JSONObject program = scenario.optJSONObject("program");
            VisualElement rom = prepareRom(loader, program);
            ModelCreator creator = new ModelCreator(loader.getCircuit(), loader.getLibrary());
            model = creator.createModel(false);
            KeyQueue keys = new KeyQueue();
            Keyboard keyboard = spec.has("keyboard") ? (Keyboard) element(creator, Keyboard.class,
                    spec.getString("keyboard"), false).getElement() : null;
            if (keyboard != null)
                keyboard.setKeyboard(keys);
            Display screen = spec.has("screen") ? new Display(creator, spec.getJSONObject("screen")) : null;
            ObservableValue clock = null;
            List<Events> events = new ArrayList<>();
            JSONArray rules = scenario.optJSONArray("events");
            if (rules != null)
                for (int i = 0; i < rules.length(); i++)
                    events.add(new Events(rules.getJSONObject(i)));
            if (program != null)
                loadProgram(programRoot, program, creator, model, rom);
            else {
                var attrs = loader.getCircuit().getAttributes();
                if (attrs.get(Keys.PRELOAD_PROGRAM)) {
                    var image = new FileLocator(attrs.get(Keys.PROGRAM_TO_PRELOAD))
                            .setBaseFile(Path.of(circuit).toFile()).locate();
                    new ProgramMemoryLoader(image, attrs.get(Keys.BIG_ENDIAN_SETTING)).preInit(model);
                }
            }
            trace = new Trace(model, spec.optJSONArray("trace"));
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
                JSONObject phases = step.has("phases") ? step.getJSONObject("phases") : new JSONObject();
                fields(phases, PHASES);
                require(ticks > 0 || phases.length() == 0, "Phase assertions require a positive tick count.");
                JSONObject until = step.has("until") ? step.getJSONObject("until") : null;
                ObservableValue stop = null;
                String stopName = "";
                Object stopValue = null;
                if (until != null) {
                    fields(until, Set.of("signal", "value"));
                    stopName = until.getString("signal");
                    stop = signal(model, stopName);
                    stopValue = until.get("value");
                }
                if (ticks > 0 && clock == null) {
                    clock = clock(model, spec.has("clock") ? spec.getString("clock") : null);
                    clock.setBool(false);
                    model.doStep(false);
                }
                trace.sample(index + 1, elapsedTicks, "inputs");
                long startTick = elapsedTicks;
                for (int i = 0; i < ticks && (stop == null || !matches(stop, stopValue, stopName)); i++) {
                    elapsedTicks++;
                    trace.sample(index + 1, elapsedTicks, "before");
                    checked += checkPhase(model, phases, events, "before", elapsedTicks);
                    clock.setBool(true);
                    model.doStep(false);
                    trace.sample(index + 1, elapsedTicks, "rising");
                    checked += checkPhase(model, phases, events, "rising", elapsedTicks);
                    clock.setBool(false);
                    model.doStep(false);
                    trace.sample(index + 1, elapsedTicks, "falling");
                    checked += checkPhase(model, phases, events, "falling", elapsedTicks);
                }
                require(phases.length() == 0 || elapsedTicks > startTick, "The stop condition skipped all phase assertions.");
                if (stop != null) {
                    require(matches(stop, stopValue, stopName),
                            "Tick " + elapsedTicks + ": timed out waiting for '" + stopName + "' = " + stopValue
                            + ", observed " + observed(stop) + ".");
                    checked++;
                }
                if (step.has("signals"))
                    checked += checkSignals(model, step.getJSONObject("signals"), "Tick " + elapsedTicks);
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
            for (Events event : events) {
                event.finish();
                checked++;
            }
            require(checked > 0, "Expected at least one peripheral assertion.");
            System.out.println(name + ": passed (" + checked + " checked values)");
            return checked;
        } catch (IllegalArgumentException | JSONException error) {
            String location = index < steps.length() ? "step " + (index + 1) : "end of case";
            throw new IllegalArgumentException(name + ", " + location + ": " + error.getMessage(), error);
        } finally {
            if (trace != null && !trace.watched.isEmpty())
                traces.put(new JSONObject().put("case", name).put("samples", new JSONArray(trace.samples)));
            if (model != null)
                model.close();
        }
    }

    public static void main(String[] args) throws Exception {
        JSONArray traces = new JSONArray();
        int status = 0;
        try {
            JSONObject spec = new JSONObject(Files.readString(Path.of(args[1])));
            fields(spec, Set.of("keyboard", "clock", "screen", "cases", "trace"));
            JSONArray cases = spec.getJSONArray("cases");
            require(cases.length() > 0, "Provide at least one peripheral scenario.");
            long checked = 0;
            Path root = args.length == 4 ? Path.of(args[3]).toRealPath() : Path.of(args[0]).toRealPath().getParent();
            for (int i = 0; i < cases.length(); i++)
                checked += runCase(args[0], spec, cases.getJSONObject(i), traces, root);
            System.out.println("Peripheral scenarios passed: " + cases.length() + " cases, " + checked + " checked values.");
        } catch (IllegalArgumentException | JSONException error) {
            System.err.println(error.getMessage());
            status = 1;
        } finally {
            if (args.length >= 3 && !args[2].isEmpty())
                Files.writeString(Path.of(args[2]), traces.toString(2) + "\n");
        }
        if (status != 0)
            System.exit(status);
    }
}
