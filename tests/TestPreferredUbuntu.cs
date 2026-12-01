using System;
using AILaunch;

class TestPreferredUbuntu
{
    static void Expect(string expected, string output)
    {
        string actual = Platform.PreferredUbuntu(output);
        if (actual != expected) throw new Exception("Expected '" + expected + "', got '" + actual + "'");
    }

    static void Main()
    {
        Expect("Ubuntu", "  NAME            STATE           VERSION\r\n* Debian          Running         2\r\n  Ubuntu-22.04    Stopped         2\r\n  Ubuntu          Stopped         2\r\n");
        Expect("Ubuntu-24.04", "  NAME            STATE           VERSION\n  Ubuntu          Running         1\n  Ubuntu-24.04    Stopped         2\n");
        Expect("", "  NAME            STATE           VERSION\n* Debian          Running         2\n  Ubuntu          Stopped         1\n");
        Expect("", "  Ubuntu;bad       Stopped         2\n");
        Expect("", "");
        Console.WriteLine("PASS Ubuntu WSL 2 selection and fallback");
    }
}
