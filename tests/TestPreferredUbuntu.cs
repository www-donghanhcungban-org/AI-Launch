using System;
using AILaunch;
using System.Reflection;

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
        MethodInfo join = typeof(Platform).GetMethod("JoinArguments", BindingFlags.NonPublic | BindingFlags.Static);
        string flags = (string)join.Invoke(null, new object[] { new string[] { "--list", "--quiet" } });
        if (flags != "--list --quiet") throw new Exception("WSL flags must be unquoted: " + flags);
        string launch = (string)join.Invoke(null, new object[] { new string[] { "--distribution", "Ubuntu", "--exec", "bash", "-lic", "echo hello" } });
        if (launch != "--distribution Ubuntu --exec bash -lic \"echo hello\"") throw new Exception("Invalid launch arguments: " + launch);
        Console.WriteLine("PASS Ubuntu WSL 2 selection and argument quoting");
    }
}
