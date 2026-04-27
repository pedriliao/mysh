#!/bin/bash
PROGRAM="python3 /home/mysh.py"
cd io_files
pass=0
fail=0
for input_file in *.in; do
  output_file="${input_file%.in}.out"
  $PROGRAM < "$input_file" > temp_output 2> temp_error
  echo "" >> temp_output
  if [ -s temp_error ]; then
    echo "Comparing stderr with $output_file..."
    if diff -q temp_error "$output_file" > /dev/null 2>&1; then
      echo "PASS: $input_file (stderr)"
      pass=$((pass + 1))
    else
      echo "FAIL: $input_file (stderr)"
      echo "Expected stderr:"
      cat "$output_file"
      echo ""
      echo "Got stderr:"
      cat temp_error
      fail=$((fail + 1))
    fi
  else
    echo "Comparing stdout with $output_file..."
    if diff -q temp_output "$output_file" > /dev/null 2>&1; then
      echo "PASS: $input_file (stdout)"
      pass=$((pass + 1))
    else
      echo "FAIL: $input_file (stdout)"
      echo "Expected stdout:"
      cat "$output_file"
      echo ""
      echo "Got stdout:"
      cat temp_output
      fail=$((fail + 1))
    fi
  fi
  rm temp_output temp_error
done

echo ""
echo "Total Passed: $pass"
echo "Total Failed: $fail"

cd ..

