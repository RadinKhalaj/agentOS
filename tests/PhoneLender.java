package io.github.radinkhalaj.agentos;

import java.util.ArrayList;
import java.util.Arrays;

/** Runs the Android app's worker without a phone: link, provider, API address, key, models. With only "check", asks every real service what it says to a wrong key. */
public final class PhoneLender {
    public static void main(String[] args) throws Exception {
        Brain.SLOW = 0.01;
        if (args[0].equals("check")) {
            for (Account.Provider p : Account.PROVIDERS) {
                if (p.base.isEmpty()) continue;
                try {
                    System.out.println(p.id + " took it: " + Brain.models(new Account(p.id, "", "sk-wrong", new ArrayList<>())));
                } catch (Brain.Failed e) {
                    System.out.println(p.id + " " + e.kind + ": " + e.getMessage());
                }
            }
            return;
        }
        Account account = new Account(args[1], args[2], args[3], Arrays.asList(args[4].split(",")));
        try {
            System.out.println("MODELS " + String.join(",", Brain.models(account)));
            new Lender(new Host(args[0]), Arrays.asList(account), System.out::println).run();
        } catch (Host.Refused | Brain.Failed e) {
            System.out.println("REFUSED " + e.getMessage());
        } catch (java.io.IOException e) {
            System.out.println("IO " + e.getMessage());
        }
    }
}
