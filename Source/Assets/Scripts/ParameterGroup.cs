using UnityEngine;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;

// A problem with the parameter file: the program exits with code 2 (docs/FANG_LAB_SPEC.md, section 2).
public class ParameterException : System.Exception
{
    public ParameterException(string message) : base(message) { }
}

// A run that cannot go on, with its exit code and a message for the user, no stack trace
// (docs/FANG_LAB_SPEC.md, section 2): 4 when the container is too short for the grains, 5 when Max
// Run Time ran out while the shapes were built.
public class RunStopException : System.Exception
{
    public int code;
    public RunStopException(int code, string message) : base(message) { this.code = code; }
}

public class ParameterGroup
{

    public string[] parameterName;
    public string[] parameterValue;
    public int[] parameterLine;          // line number (from 1) of each key in the file
    public string fileName = "";

    // Keys the program has asked for, so CheckUnknownKeys can name the ones it never read.
    HashSet<string> requestedKeys = new HashSet<string>();

    //===================================================================
    // Used for the "Parameters" string of a grain group (comma-separated, not a file).
    public ParameterGroup(string[] textData)
    {
        AnalyzeParameters(textData, false);
    }
    //===================================================================

    //===================================================================
    // Used for the parameter file. A key that appears twice is an error.
    public ParameterGroup(string fileLocation)
    {
        fileName = fileLocation;
        if (System.IO.File.Exists(fileLocation) == false)
        {
            throw new ParameterException("parameter file not found: " + fileLocation);
        }

        // Load Text File
        string rawData = System.IO.File.ReadAllText(fileLocation);
        string[] textData = rawData.Split('\n');

        AnalyzeParameters(textData, true);

    }
    //===================================================================

    //===================================================================
    private void AnalyzeParameters(string[] textData, bool isFile)
    {
        List<string> names = new List<string>();
        List<string> values = new List<string>();
        List<int> lines = new List<int>();

        for (int i = 0; i < textData.Length; i++)
        {
            // A UTF-8 byte order mark and Windows line endings are not part of the text
            string line = textData[i].Replace("\uFEFF", "").TrimEnd('\r');
            if (line.Trim().Length == 0 || line.TrimStart()[0] == '-')
            {
                continue;
            }

            int indexEqualSign = line.IndexOf('=');
            if (indexEqualSign < 0)
            {
                if (isFile) throw new ParameterException(Where(i + 1) + "has no '=': " + line.Trim());
                continue;
            }

            string name = line.Substring(0, indexEqualSign).Trim();
            string value = line.Substring(indexEqualSign + 1).Trim();

            int previous = names.IndexOf(name);
            if (previous >= 0 && isFile)
            {
                throw new ParameterException("key '" + name + "' appears twice in " + fileName + ": lines " + lines[previous] + " and " + (i + 1));
            }

            names.Add(name);
            values.Add(value);
            lines.Add(i + 1);
        }

        parameterName = names.ToArray();
        parameterValue = values.ToArray();
        parameterLine = lines.ToArray();
    }
    //===================================================================

    //===================================================================
    private string Where(int lineNumber)
    {
        return fileName + " line " + lineNumber + " ";
    }
    //===================================================================

    //===================================================================
    public bool hasKey(string parameterNameString)
    {
        return System.Array.IndexOf(parameterName, parameterNameString) >= 0;
    }
    //===================================================================

    //===================================================================
    // Every getter goes through here: a missing key is an error naming the key.
    public string getString(string parameterNameString) {
        requestedKeys.Add(parameterNameString);
        int results = System.Array.IndexOf(parameterName, parameterNameString);
        if (results < 0)
        {
            throw new ParameterException("missing key '" + parameterNameString + "' in " + fileName);
        }
        return (parameterValue[results]);
    }
    //===================================================================

    //===================================================================
    private ParameterException BadValue(string parameterNameString, string value, string expected)
    {
        int index = System.Array.IndexOf(parameterName, parameterNameString);
        string where = (index >= 0 && parameterLine[index] > 0) ? " (" + Where(parameterLine[index]).Trim() + ")" : "";
        return new ParameterException("key '" + parameterNameString + "' has value '" + value + "', expected " + expected + where);
    }
    //===================================================================

    //===================================================================
    private float ParseNumber(string parameterNameString, string text, string value)
    {
        float result;
        if (float.TryParse(text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out result) == false || float.IsNaN(result) || float.IsInfinity(result))
        {
            throw BadValue(parameterNameString, value, "a number");
        }
        return result;
    }
    //===================================================================

    //===================================================================
    // "[a b c]" -> {a, b, c}; the count must match.
    private float[] ParseList(string parameterNameString, int count)
    {
        string value = getString(parameterNameString);
        string inner = value.Trim();
        if (inner.StartsWith("[") == false || inner.EndsWith("]") == false)
        {
            throw BadValue(parameterNameString, value, "[" + count + " numbers]");
        }
        string[] parts = inner.Substring(1, inner.Length - 2).Split(new char[] { ' ', '\t' }, System.StringSplitOptions.RemoveEmptyEntries);
        if (parts.Length != count)
        {
            throw BadValue(parameterNameString, value, "[" + count + " numbers]");
        }
        float[] numbers = new float[count];
        for (int i = 0; i < count; i++)
        {
            numbers[i] = ParseNumber(parameterNameString, parts[i], value);
        }
        return numbers;
    }
    //===================================================================

    //===================================================================
    public float getFloat(string parameterNameString) {
        string value = getString(parameterNameString);
        return ParseNumber(parameterNameString, value, value);
    }
    public float getFloat(string parameterNameString, float defaultValue)
    {
        requestedKeys.Add(parameterNameString);
        return hasKey(parameterNameString) ? getFloat(parameterNameString) : defaultValue;
    }
    //===================================================================

    //===================================================================
    public int getInteger(string parameterNameString) {
        string value = getString(parameterNameString);
        int result;
        if (int.TryParse(value, NumberStyles.Integer, CultureInfo.InvariantCulture, out result) == false)
        {
            throw BadValue(parameterNameString, value, "a whole number");
        }
        return result;
    }
    public int getInteger(string parameterNameString, int defaultValue)
    {
        requestedKeys.Add(parameterNameString);
        return hasKey(parameterNameString) ? getInteger(parameterNameString) : defaultValue;
    }
    //===================================================================

    //===================================================================
    public bool getBoolean(string parameterNameString) {
        string value = getString(parameterNameString);
        bool result;
        if (bool.TryParse(value, out result) == false)
        {
            throw BadValue(parameterNameString, value, "True or False");
        }
        return result;
    }
    public bool getBoolean(string parameterNameString, bool defaultValue)
    {
        requestedKeys.Add(parameterNameString);
        return hasKey(parameterNameString) ? getBoolean(parameterNameString) : defaultValue;
    }
    //===================================================================

    //===================================================================
    public Vector3 getVector3(string parameterNameString)
    {
        float[] n = ParseList(parameterNameString, 3);
        return new Vector3(n[0], n[1], n[2]);
    }
    //===================================================================

    //===================================================================
    public Vector2 getVector2(string parameterNameString)
    {
        float[] n = ParseList(parameterNameString, 2);
        return new Vector2(n[0], n[1]);
    }

    //===================================================================
    // Only an exact name is accepted (any case); Enum.Parse alone would also take "3" or "Box, Cylinder".
    public Type getEnum<Type>(string parameterNameString){
        string resultsString = getString(parameterNameString);
        foreach (string name in System.Enum.GetNames(typeof(Type)))
        {
            if (string.Equals(name, resultsString, System.StringComparison.OrdinalIgnoreCase))
            {
                return (Type)System.Enum.Parse(typeof(Type), name);
            }
        }
        throw BadValue(parameterNameString, resultsString, "one of " + string.Join(", ", System.Enum.GetNames(typeof(Type))));
    }
    //===================================================================

    //===================================================================
    public Color getColor(string parameterNameString)
    {
        float[] n = ParseList(parameterNameString, 4);
        return new Color(n[0] / 255f, n[1] / 255f, n[2] / 255f, n[3] / 255f);
    }
    //===================================================================

    //===================================================================
    // "[a b]" gives (a, b); a single number a gives (a, a).
    public Vector2 GetRange(string parameterNameString)
    {
        string value = getString(parameterNameString).Trim();
        if (value.StartsWith("["))
        {
            return getVector2(parameterNameString);
        }
        float single = ParseNumber(parameterNameString, value, value);
        return new Vector2(single, single);
    }
    //===================================================================

    //===================================================================
    // A key the program never asked for is an error. A key of a bed or grain section the program
    // did not read (for example "Bed 2 Name" with Number of Beds = 1) is known when the same key of
    // a section it did read is known: "Bed # Grain # Name" stands for every bed and grain number.
    public void CheckUnknownKeys()
    {
        HashSet<string> knownPatterns = new HashSet<string>();
        foreach (string key in requestedKeys) knownPatterns.Add(SectionPattern(key));

        for (int i = 0; i < parameterName.Length; i++)
        {
            string key = parameterName[i];
            if (requestedKeys.Contains(key) == false && knownPatterns.Contains(SectionPattern(key)) == false)
            {
                throw new ParameterException("unknown key '" + key + "' at " + Where(parameterLine[i]).Trim());
            }
        }
    }

    private static string SectionPattern(string key)
    {
        return System.Text.RegularExpressions.Regex.Replace(key, @"^Bed \d+ (Grain \d+ )?", m => "Bed # " + (m.Groups[1].Success ? "Grain # " : ""));
    }
    //===================================================================

}
