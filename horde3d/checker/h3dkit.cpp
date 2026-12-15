// h3dkit: one library with both kit programs' entry points, called with the same arguments as the programs.
#if defined(_WIN32)
#define H3DKIT_API extern "C" __declspec(dllexport)
#else
#define H3DKIT_API extern "C" __attribute__((visibility("default")))
#endif

int h3dcheck_entry(int argc, char **argv);
int colladaconv_entry(int argc, char **argv);

H3DKIT_API int h3dcheck_main(int argc, char **argv) { return h3dcheck_entry(argc, argv); }
H3DKIT_API int colladaconv_main(int argc, char **argv) { return colladaconv_entry(argc, argv); }
