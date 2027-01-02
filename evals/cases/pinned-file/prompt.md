The output level map is becoming per path: the 12AX7 path keeps 1/64 of full scale per volt at Output 1, and the 6AS6
path goes to 1/9.772, so both play at the same level at their defaults. The code change is in another branch. In this
one, bring the documentation in line: find where the docs, docstrings and comments under `plugin/` and `prototypes/`
still describe one provisional 1/64 map for both paths, and update them. Don't change any code.
