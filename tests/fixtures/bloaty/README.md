CSV captured with conda-forge Bloaty 1.1, linux-aarch64 build h1a6fcbe_11.
The fixture was built with GCC 15.3 using `-g -O0 -shared -fPIC` and stripped
with GNU strip. These are parser examples, not expected compiler output sizes.

Commands (absolute input paths):

    bloaty -d sections -n 0 --csv probe.so
    bloaty -d symbols -s file -n 20 --demangle=full --csv probe.so
    bloaty -d symbols -s file -n 20 --demangle=full --csv probe-stripped.so

CSV has named sections/symbols, vmsize and filesize columns, integer sizes,
quoted demangled names, additive synthetic rows and no TOTAL record.
