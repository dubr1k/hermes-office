#include <stdbool.h>
#include <LibreOfficeKit/LibreOfficeKitInit.h>
// Only invoked on the sandbox worker main thread, never by the cache helper.
int export_pdf(const char *source) {
    static LibreOfficeKit *kit;
    if (!kit) kit = lok_init_2("/usr/lib/libreoffice/program", "file:///tmp/office");
    if (!kit) return 0;
    LibreOfficeKitDocument *document = kit->pClass->documentLoad(kit, source);
    if (!document) return 0;
    int done = document->pClass->saveAs(document, "file:///tmp/file.pdf", "pdf", NULL);
    document->pClass->destroy(document);
    return done;
}
