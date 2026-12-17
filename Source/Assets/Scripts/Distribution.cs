using System.Collections;
using UnityEngine;
using System.Globalization;

// A problem with a PSD file: the program exits with code 3 (docs/FANG_LAB_SPEC.md, section 2).
public class PsdException : System.Exception
{
    public PsdException(string message) : base(message) { }
}

public class Distribution{

    //===================================================================
    // Variables
    public float[,] pdfData;
    public float[,] cdfData;
    public bool isInterpolateCDF = false;
    public float maximumValue;
    public float minimumValue;
    //===================================================================

    //===================================================================
    // Initialize the distrbution
    public Distribution(string fileName, bool useVolumeProportion, float PDFMultiplier, float PDFOffset)
    {
        pdfData = loadData(fileName);
        normalizePDF();
        if (useVolumeProportion == true) {pdfData = convertPdfToVolumetric();}
        if (PDFMultiplier != 1) { pdfData = MultiplyLength(pdfData, PDFMultiplier); }
        if (PDFOffset != 0) { pdfData = AddToLength(pdfData, PDFOffset); }
        cdfData = Pdf2Cdf();
        GetMaxMinValue(out minimumValue, out maximumValue);
        //printPDForCDF(cdfData);

    }
    public Distribution(float[,] pdfData)
    {
        this.pdfData = pdfData;
        normalizePDF();
        //printPDForCDF(pdfData);
        cdfData = Pdf2Cdf();
        GetMaxMinValue(out minimumValue, out maximumValue);
    }
    //===================================================================

    //===================================================================
    // Multiplly Length by a number
    public float[,] MultiplyLength(float[,] table, float PDFMultiplier)
    {
        float[,] resultsTable = pdfData;
        int nDataPoints = pdfData.GetLength(0);

        for (int i = 0; i < nDataPoints; i++)
        {
            resultsTable[i, 0] = pdfData[i, 0] * PDFMultiplier;
        }

        return resultsTable;
    }
    //===================================================================

    //===================================================================
    // Add to length
    public float[,] AddToLength(float[,] table, float PDFOffset)
    {
        float[,] resultsTable = pdfData;
        int nDataPoints = pdfData.GetLength(0);

        for (int i = 0; i < nDataPoints; i++)
        {
            resultsTable[i, 0] = pdfData[i, 0] + PDFOffset;
        }

        return resultsTable;
    }
    //===================================================================

    //===================================================================
    // Load PDF Data from a file: one "diameter,proportion" row per line. Blank lines and lines
    // starting with '-' (but not '-' and a number) are skipped; a byte order mark and Windows
    // line endings are accepted. A row with proportion 0 is legal whatever its diameter (the
    // shipped files pad with rows like "0,0" and "-0.01,0") and is dropped: it is never sampled.
    public float[,] loadData(string fileName)
    {
        if (System.IO.File.Exists(fileName) == false)
        {
            throw new PsdException("PSD file not found: " + fileName);
        }

        string[] textData = System.IO.File.ReadAllText(fileName).Split('\n');
        System.Collections.Generic.List<float[]> rows = new System.Collections.Generic.List<float[]>();
        bool hasPositiveRow = false;

        for (int i = 0; i < textData.Length; i++)
        {
            string line = textData[i].Replace("\uFEFF", "").Trim();
            // '-' starts a comment, unless a number follows (a negative diameter is a bad row)
            bool isNegativeNumber = line.Length > 1 && line[0] == '-' && (char.IsDigit(line[1]) || line[1] == '.');
            if (line.Length == 0 || (line[0] == '-' && isNegativeNumber == false))
            {
                continue;
            }

            string[] splitText = line.Split(',');
            float diameter = 0, proportion = 0;
            bool isRow = splitText.Length == 2
                && float.TryParse(splitText[0].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out diameter)
                && float.TryParse(splitText[1].Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out proportion)
                && IsFinite(diameter) && IsFinite(proportion);
            if (isRow == false)
            {
                throw new PsdException(fileName + " line " + (i + 1) + ": '" + line + "' is not 'diameter,proportion'");
            }
            if (proportion < 0)
            {
                throw new PsdException(fileName + " line " + (i + 1) + ": '" + line + "': the proportion is negative");
            }
            if (proportion == 0)
            {
                continue;
            }
            if (diameter <= 0)
            {
                throw new PsdException(fileName + " line " + (i + 1) + ": '" + line + "': a row with a positive proportion needs a diameter above 0");
            }

            rows.Add(new float[] { diameter, proportion });
            hasPositiveRow = true;
        }

        if (hasPositiveRow == false)
        {
            throw new PsdException(fileName + ": no row with a positive proportion");
        }

        float[,] readData = new float[rows.Count, 2];
        for (int i = 0; i < rows.Count; i++)
        {
            readData[i, 0] = rows[i][0];
            readData[i, 1] = rows[i][1];
        }
        return readData;
    }

    static bool IsFinite(float x) { return float.IsNaN(x) == false && float.IsInfinity(x) == false; }
    //===================================================================

    //===================================================================
    // Retruns the maximum and minimum Value
    private void GetMaxMinValue(out float minValue, out float maxValue)
    {
        int nDataPoint = pdfData.GetLength(0);

        maxValue = float.MinValue;
        minValue = float.MaxValue;


        for (int i = 1; i <= nDataPoint - 1; i++)
        {
            if (pdfData[i, 0] > maxValue & pdfData[i, 1] > 0)
            {
                maxValue = pdfData[i, 0];
            }

            if (pdfData[i, 0] < minValue & pdfData[i, 1] > 0)
            {
                minValue = pdfData[i, 0];
            }
        }

    }
    //===================================================================

    //===================================================================
    // Convert PDF to volumetric PDF (Not based on Count)
    private float[,] convertPdfToVolumetric()
    {
        float[,] volumetricPdfData = pdfData;
        int nDataPoints = pdfData.GetLength(0);

        float totalPDF = 0;
        for(int i = 0; i< nDataPoints; i++)
        {
            float newPDFValueUnormalized = 1 / Mathf.Pow(pdfData[i, 0], 3) * pdfData[i, 1];
            volumetricPdfData[i, 1] = newPDFValueUnormalized;
            totalPDF += newPDFValueUnormalized;
        }

        for (int i = 0; i < nDataPoints; i++)
        {
            volumetricPdfData[i, 1] = volumetricPdfData[i, 1] / totalPDF;
        }

        return volumetricPdfData;
    }
    //===================================================================

    //===================================================================
    // Convert PDF volume

    public delegate float VolumeCalculator(float d, float prop);

    public float GetVolume(Grain.GrainType grainType=Grain.GrainType.Sphere)
    {

        int nDataPoints = pdfData.GetLength(0);

        VolumeCalculator vc;
        if (grainType == Grain.GrainType.Cube || grainType== Grain.GrainType.DeformedCube)
        {
            vc = delegate (float d, float prop)
            { return Mathf.Pow(d, 3) * prop;};
        }
        else
        {
            vc = delegate (float d, float prop)
            {return 4.0f / 3.0f * Mathf.PI * Mathf.Pow(d/2, 3) * prop; };
        }


        float totalVolume = 0;
        for (int i = 0; i < nDataPoints; i++)
        {
            float currentVolume = vc(pdfData[i, 0], pdfData[i, 1]);
            totalVolume += currentVolume;
        }
        return totalVolume;
    }
    //===================================================================

    //===================================================================
    // Calculates the CDF from a PDF
    private float[,] Pdf2Cdf()
    {
        int nDataPoint = pdfData.GetLength(0);
        float[,] cdfResults = new float[nDataPoint, 2];

        cdfResults[0, 0] = pdfData[0, 0];
        cdfResults[0, 1] = pdfData[0, 1];

        for (int i = 1; i <= nDataPoint - 1; i++)
        {
            cdfResults[i, 0] = pdfData[i, 0];
            cdfResults[i, 1] = cdfResults[i - 1, 1] + pdfData[i, 1];
        }

        return cdfResults;
    }
    //===================================================================

    //===================================================================
    // Sample value from CDF
    public float GetValuefromCDF(float prop)
    {
        return GetValuefromCDF(prop, false);
    }
    public float GetValuefromCDF(float prop, bool isInterpolateCDF)
    {

        float value = 0;
        int nDataPoint = cdfData.GetLength(0);


        // Discrete CDF Sampling. A row with proportion 0 is never picked. When rounding leaves the
        // last cumulative value just below prop (0.99999976 < 1), the last row with a positive
        // proportion is picked instead of returning 0.
        if (isInterpolateCDF == false)
        {
            bool found = false;
            for (int i = 0; i <= nDataPoint - 1; i++)
            {
                if (cdfData[i, 1] - prop >= 0 && pdfData[i, 1] > 0)
                {
                    value = cdfData[i, 0];
                    found = true;
                    break;
                }

            }
            for (int i = nDataPoint - 1; found == false && i >= 0; i--)
            {
                if (pdfData[i, 1] > 0)
                {
                    value = cdfData[i, 0];
                    found = true;
                }
            }

        }

        // Continueous CDF Sampling
        if (isInterpolateCDF == true)
        {
            for (int i = 0; i <= nDataPoint - 1; i++)
            {
                if (cdfData[i, 1] - prop >= 0)
                {
                    value = cdfData[i - 1, 0] + (cdfData[i, 0] - cdfData[i - 1, 0]) * (prop - cdfData[i - 1, 1]) / (cdfData[i, 1] - cdfData[i - 1, 1]);
                    break;
                }

            }

        }

        return value;
    }
    //===================================================================

    //===================================================================
    // Remove Value and Renormalize
    public void removePdfValue(int indexToRemove)
    {

        int nDataPoints = pdfData.GetLength(0);
        float[,] newPdfData = new float[nDataPoints - 1, 2];

        int newIndex = 0;
        float totalPDF = 0;
        for (int i = 0; i < nDataPoints; i++)
        {
            if (i != indexToRemove) {
                newPdfData[newIndex, 0] = pdfData[i, 0];
                newPdfData[newIndex, 1] = pdfData[i, 1];
                totalPDF += pdfData[i, 1];
                newIndex += 1;
            }
        }

        for (int i = 0; i < nDataPoints-1; i++)
        {
            //newPdfData[i, 0] = newPdfData[i, 0];
            newPdfData[i, 1] = newPdfData[i, 1]/totalPDF;
        }


        pdfData = newPdfData;

        if (nDataPoints != 0){
            cdfData = Pdf2Cdf();
            GetMaxMinValue(out minimumValue, out maximumValue);
        }

    }
    //===================================================================

    // Normalize PDF
    public void normalizePDF()
    {

        int nDataPoints = pdfData.GetLength(0);
        float[,] newPdfData = new float[nDataPoints, 2];

        float totalPDF = 0;
        for (int i = 0; i < nDataPoints; i++)
        {
                newPdfData[i, 0] = pdfData[i, 0];
                newPdfData[i, 1] = pdfData[i, 1];
                totalPDF += pdfData[i, 1];
        }

        // Every row, the last one too. (1.3 skipped the last row, which was harmless only because
        // 1.3 read the blank line at the end of a file as an extra zero row.)
        for (int i = 0; i < nDataPoints; i++)
        {
            newPdfData[i, 1] = newPdfData[i, 1] / totalPDF;
        }

        pdfData = newPdfData;
    }

    //===================================================================
    // Print Table
    public void printPDForCDF(float[,] table)
    {
        int nDataPoints = table.GetLength(0);

        for (int i = 0; i < nDataPoints; i++)
        {
            Debug.Log("Line " + i + ": " + table[i, 0] + ", " + table[i, 1]);
        }

    }
    //===================================================================


}
