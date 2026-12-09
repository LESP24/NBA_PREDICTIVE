import unittest
import sys

# Run the test discovery
loader = unittest.TestLoader()
suite = loader.discover('tests', pattern='*.py')

runner = unittest.TextTestRunner(verbosity=0)
result = runner.run(suite)

# Print summary
print(f"\n=== SUMMARY ===")
print(f"Tests run: {result.testsRun}")
print(f"Failures: {len(result.failures)}")
print(f"Errors: {len(result.errors)}")
print(f"OK: {result.testsRun - len(result.failures) - len(result.errors)}")

if result.failures:
    print("\nFAILURES:")
    for test, traceback in result.failures:
        print(f"  - {test}")

if result.errors:
    print("\nERRORS:")
    for test, traceback in result.errors:
        print(f"  - {test}")

sys.exit(0 if result.wasSuccessful() else 1)