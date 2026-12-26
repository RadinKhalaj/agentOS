package io.github.radinkhalaj.agentos;

import java.util.ArrayList;
import java.util.List;

/** Runs the Android app's worker without a phone: link, API address, key, models. */
public final class PhoneLender {
    public static void main(String[] args) throws Exception {
        Claude.SLOW = 0.01;
        List<Claude.Model> models = new ArrayList<>();
        for (Claude.Model m : Claude.MODELS) if (("," + args[3] + ",").contains("," + m.name + ",")) models.add(m);
        try {
            Claude.check(args[1], args[2]);
            new Lender(new Host(args[0]), args[1], args[2], models, System.out::println).run();
        } catch (Host.Refused | Claude.Failed e) {
            System.out.println("REFUSED " + e.getMessage());
        } catch (java.io.IOException e) {
            System.out.println("IO " + e.getMessage());
        }
    }
}
