project('native-probe', 'c', version: '1.0.0', meson_version: '>=1.8')
python = find_program('python3')
generated = custom_target('generated-header', output: 'generated.h',
  input: 'generate.py', command: [python, '@INPUT@', '@OUTPUT@'])
subdir('lib')
executable('probe', 'main.c', link_with: common, install: true)
shared_module('probe-plugin', 'plugin.c', link_with: common, install: true)
