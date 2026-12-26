package io.github.radinkhalaj.agentos;

import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.Base64;
import java.util.Map;
import java.util.TreeMap;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** The project's files for one task, held in memory. Nothing is run and nothing touches the phone's own files. */
final class Project {
    /** Something the model can put right, so it is told. */
    static final class Wrong extends Exception {
        Wrong(String why) { super(why); }
    }

    private static final int PAGE = 100_000;  // characters read at once
    private final Map<String, byte[]> files = new TreeMap<>();  // null: too big, only its name was sent
    private final Map<String, byte[]> before;

    Project(JSONArray sent) throws JSONException {
        for (int i = 0; i < sent.length(); i++) {
            JSONObject f = sent.getJSONObject(i);
            files.put(f.getString("path"), f.has("data") ? Base64.getDecoder().decode(f.getString("data")) : null);
        }
        before = new TreeMap<>(files);
    }

    String list(String under) {
        String at = under.replaceAll("^(\\./)+|^\\.$|/+$", "");
        StringBuilder out = new StringBuilder();
        int shown = 0;
        for (Map.Entry<String, byte[]> f : files.entrySet()) {
            if (!at.isEmpty() && !f.getKey().startsWith(at + "/") && !f.getKey().equals(at)) continue;
            if (++shown > 2000) return out + "... and more. List a directory instead.";
            out.append(f.getKey()).append(f.getValue() == null ? " (too big to open here)" : " (" + f.getValue().length + " bytes)").append('\n');
        }
        return shown == 0 ? "No files there." : out.toString();
    }

    String search(String text) throws Wrong {
        if (text.isEmpty()) throw new Wrong("Say what to look for.");
        StringBuilder out = new StringBuilder();
        int found = 0;
        for (String path : files.keySet()) {
            String all;
            try {
                all = text(path);
            } catch (Wrong e) {
                continue;
            }
            if (!all.contains(text) && !all.toLowerCase().contains(text.toLowerCase())) continue;
            String[] lines = all.split("\n", -1);
            for (int i = 0; i < lines.length; i++) {
                if (!lines[i].toLowerCase().contains(text.toLowerCase())) continue;
                if (++found > 200) return out + "... and more. Search for something more specific.";
                out.append(path).append(':').append(i + 1).append(": ").append(lines[i].length() > 300 ? lines[i].substring(0, 300) + "..." : lines[i]).append('\n');
            }
        }
        return found == 0 ? "Not found." : out.toString();
    }

    String read(String path, int from) throws Wrong {
        String all = text(path);
        if (from < 0 || from > all.length()) throw new Wrong("The file has " + all.length() + " characters.");
        int to = Math.min(all.length(), from + PAGE);
        return all.isEmpty() ? "(the file is empty)" : all.substring(from, to) + (to < all.length() ? "\n[Goes on. Read again with from=" + to + "]" : "");
    }

    void write(String path, String content) throws Wrong {
        for (String part : path.split("/", -1)) {
            if (part.isEmpty() || part.equals(".") || part.equals("..") || part.equalsIgnoreCase(".git")) {
                throw new Wrong("Give a path inside the project, like src/app.py.");
            }
        }
        if (path.contains("\\") || path.indexOf('\0') >= 0) throw new Wrong("Separate directories with /.");
        for (String other : files.keySet()) {
            if (other.startsWith(path + "/") || path.startsWith(other + "/")) throw new Wrong(other + " is in the way.");
        }
        files.put(path, content.getBytes(StandardCharsets.UTF_8));
    }

    void edit(String path, String old, String with, boolean all) throws Wrong {
        String text = text(path);
        int at = old.isEmpty() ? -1 : text.indexOf(old);
        if (at < 0) throw new Wrong("That text isn't in the file. Read it again and copy the text exactly.");
        if (!all && text.indexOf(old, at + 1) >= 0) throw new Wrong("That text is in the file more than once. Include more around it, or set all.");
        write(path, all ? text.replace(old, with) : text.substring(0, at) + with + text.substring(at + old.length()));
    }

    void delete(String path) throws Wrong {
        if (!files.containsKey(path)) throw new Wrong("There is no " + path + ".");
        files.remove(path);
    }

    private String text(String path) throws Wrong {
        if (!files.containsKey(path)) throw new Wrong("There is no " + path + ".");
        byte[] data = files.get(path);
        if (data == null) throw new Wrong(path + " is too big to open here.");
        try {
            return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(data)).toString();
        } catch (CharacterCodingException e) {
            throw new Wrong(path + " isn't text.");
        }
    }

    /** What is different now, the way the host wants it. */
    JSONArray changes() throws JSONException {
        JSONArray out = new JSONArray();
        for (Map.Entry<String, byte[]> f : files.entrySet()) {
            if (f.getValue() != null && !(before.containsKey(f.getKey()) && Arrays.equals(before.get(f.getKey()), f.getValue()))) {
                out.put(new JSONObject().put("path", f.getKey()).put("data", Base64.getEncoder().encodeToString(f.getValue())));
            }
        }
        for (String path : before.keySet()) {
            if (!files.containsKey(path)) out.put(new JSONObject().put("path", path));
        }
        return out;
    }
}
